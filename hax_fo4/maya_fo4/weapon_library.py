"""The user weapon library: weapons made with the Weapon builder, kept outside the installed package.

    from maya_fo4 import weapon_library as wl
    wl.entries()                       # [entry], same format as the built-in catalogue
    wl.get("user:ak74m")
    wl.save(entry, thumbnail="<picture folder>/ak74m.png")   # add or update
    wl.duplicate("user:ak74m", "AK74M copy")
    wl.remove("user:ak74m")
    wl.export_entry("user:ak74m", "<share folder>/ak74m.f4weapon")
    wl.import_file("<share folder>/ak74m.f4weapon", folder_map={old: new}, plugin_map={old: new})

Folder: user_paths.weapon_library_folder() (toolkit data folder\\weapon_library). Each weapon is
<slug>.json with its picture in thumbnails\\<slug>.png. An entry has every field the built-in
catalogue has (id, name, category, receiver, receiver_1st, sockets, default_parts, bone_nodes,
presets, status, thumbnail) and also: user (True), source_folder (the NIF folder that was
scanned), mod_folders (folders searched first for meshes, materials and textures), plugins
(plugin files read, may be empty), review (the builder's decisions: roles, excluded files,
receiver, per socket choices, pose source), created and modified dates.

An exported .f4weapon file is a zip with entry.json and thumbnail.png. Mod folders are kept as
absolute paths. On import a folder or plugin is kept when it exists at the same path. A missing folder is then
looked for with user_paths.find_moved_folder (a move remembered on this computer, the same path on another drive,
the same folder name in a Mod Organizer 2 mods folder); the Weapon builder asks only for the folders still missing
and passes the answers as folder_map (old mod folder: new) and plugin_map (old plugin: new). folder_map wins over
the search. A plugin inside a remapped mod folder follows that folder. mods_root (older callers) still finds a
missing mod folder by its name under that folder. Every folder found or given is remembered (user_paths
remember_moved_folder), so scenes made with the sharer's paths find it as well.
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


def read_file(path):
    """The entry inside a .f4weapon file, as the sharer saved it (their paths)."""
    with zipfile.ZipFile(path, "r") as z:
        return json.loads(z.read("entry.json").decode("utf-8"))


def remap(path, folder_map):
    """path with the first folder_map key it lies in (the folder itself or below it) replaced by that key's value.
    Slashes and case do not matter; an unmapped path comes back unchanged."""
    if not path:
        return path
    n = os.path.normpath(path)
    for old, new in (folder_map or {}).items():
        o = os.path.normpath(old)
        if n.lower() == o.lower() or n.lower().startswith(o.lower() + os.sep):
            return os.path.normpath(new) + n[len(o):]
    return path


def import_file(path, mods_root=None, replace=False, folder_map=None, plugin_map=None):
    """Add a weapon from a .f4weapon file. A mod folder or plugin that exists at the same path is kept. Others:
    folder_map {old folder: new folder} and plugin_map {old plugin: new plugin} (the Weapon builder asks the user);
    a plugin inside a remapped folder follows it; mods_root finds a folder by its name under it. replace=False gives
    the weapon a new id when one with its id exists. Returns the saved entry with "missing_folders" and
    "missing_plugins" listing what is still not found, and "found_folders" ({old: new}) the folders the search
    found without folder_map or mods_root."""
    with zipfile.ZipFile(path, "r") as z:
        e = json.loads(z.read("entry.json").decode("utf-8"))
        thumb_data = z.read("thumbnail.png") if "thumbnail.png" in z.namelist() else None
    fmap, found = {}, {}
    for f in e.get("mod_folders") or []:
        if os.path.isdir(f):
            continue
        new = (folder_map or {}).get(f)
        if not new and mods_root:
            cand = os.path.join(mods_root, os.path.basename(os.path.normpath(f)))
            new = cand if os.path.isdir(cand) else None
        if not new:
            # Another drive letter, another Mod Organizer 2 install, or a move this computer already learned.
            new = user_paths.find_moved_folder(f)
            if new:
                found[f] = new
        if new:
            fmap[f] = new
            try:
                user_paths.remember_moved_folder(f, new)       # scenes made with the sharer's paths find it too
            except OSError:
                pass
    e["mod_folders"] = [remap(f, fmap) for f in e.get("mod_folders") or []]
    if e.get("source_folder"):
        e["source_folder"] = remap(e["source_folder"], fmap)
    plugins = []
    for p in e.get("plugins") or []:
        if not os.path.isfile(p):
            p = (plugin_map or {}).get(p) or remap(p, fmap)
        plugins.append(p)
    e["plugins"] = plugins
    missing = [f for f in e["mod_folders"] if not os.path.isdir(f)]
    missing_plugins = [p for p in plugins if not os.path.isfile(p)]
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
    saved["missing_plugins"] = missing_plugins
    saved["found_folders"] = found
    return saved
