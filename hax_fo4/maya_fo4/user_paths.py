"""Per-user folders and locations of the Fallout 4 tools: one settings file, outside the package.

Toolkit data folder. The texture cache, the user weapon library and the settings file live in
one folder outside the installed package, so a reinstall or an update never erases them. The
folder is, in order of precedence:

  1. the environment variable FO4_TOOLKIT_DATA (tests use a folder under work\\)
  2. the optionVar fo4ToolkitDataFolder, which the Weapon builder sets when the user picks a folder
  3. <Maya user folder>\\fo4_toolkit: Maya's own user folder (MAYA_APP_DIR, by default
     Documents\\maya), so Documents\\maya\\fo4_toolkit; the same folder when Maya is not running

Inside it: settings.json (the locations below), texcache\\ (converted textures, safe to delete)
and weapon_library\\ (user weapons).

Locations. Every place on the user's machine the tools read from is a setting in settings.json,
never a path in the code:

  game_data_folder        the Fallout 4 Data folder (the one with Fallout4.esm and the .ba2 archives)
  mesh_folders            folders of extracted game or mod meshes (each holds a meshes\\ folder)
  texture_folders         folders of extracted materials and textures (materials\\, textures\\)
  archives                more .ba2 archives to search
  mod_folders             mod manager mod folders searched for prop meshes and plugins
  animation_folder        a folder of extracted vanilla animations (holds meshes\\actors\\)
  advanced_skeleton_mel   AdvancedSkeleton.mel of the user's AdvancedSkeleton install
  rig_tools_folder        the rig's tools\\ folder (fo4_rig_tools.py), when it is not beside the rig;
                          unset, <rig_folder>\\tools is tried
  rig_folder              the FO4 rig folder (FO4_AdvancedSkeleton_Rig.ma), the value of FO4RIG_ROOT
                          that rig 1.3.0 scenes reference their rig through
  weapon_textures_folder  the shipped weapon textures (data\\weapons\\textures of the package, or of the
                          release folder when the installer left them there)

Each value comes from, in order: its environment variable (ENV below), the settings file, the
installer's defaults (hax_exporter_data\\fo4_install_settings.json beside the installed package,
written by install_fo4_tools.py: rig_folder, weapon_textures_folder), then detection. rig_folder
and weapon_textures_folder are detected each time and never written into the settings file, so a
reinstall elsewhere is never hidden by an old detected value. Detection runs once per location: what it finds is written into the settings file
(and listed under "detected"), so the user sees and can change it. A value the user clears is
stored empty and is not detected again until redetect() is called. FO4_NO_DETECT=1 turns
detection off (tests use it).

Detection, all read only:
  game_data_folder        the Bethesda registry key, the GOG registry key, every Steam library in
                          libraryfolders.vdf, the game folder of each Mod Organizer 2 instance
                          registered for Fallout 4
  mesh_folders, texture_folders, animation_folder
                          top-level folders of every fixed drive whose name holds "Fallout 4",
                          "Fallout4" or "FO4" and that hold extracted meshes, materials or
                          textures (directly or under Data\\)
  mod_folders             the prop mods the shipped ANIO table names, in the mods folder of every
                          Mod Organizer 2 instance registered for Fallout 4
  advanced_skeleton_mel   where Maya sourced AdvancedSkeleton from when it is loaded, Maya's script
                          path, the user's Maya scripts folders, and the AdvancedSkeleton shelf
                          button that AdvancedSkeleton's own installer makes

    python -m maya_fo4.user_paths        prints every location and where it came from
"""
import datetime
import json
import os
import re
import string
import sys

DATA_VAR = "fo4ToolkitDataFolder"
SETTINGS_FILE = "settings.json"

LIST_KEYS = ("mesh_folders", "texture_folders", "archives", "mod_folders")
TEXT_KEYS = ("game_data_folder", "animation_folder", "advanced_skeleton_mel", "rig_tools_folder", "rig_folder",
             "weapon_textures_folder", "texture_source_order")
KEYS = ("game_data_folder", "mesh_folders", "texture_folders", "archives", "mod_folders", "animation_folder",
        "advanced_skeleton_mel", "rig_tools_folder", "rig_folder", "weapon_textures_folder", "texture_source_order")
# texture_source_order: where the weapon tools take materials and textures from first. "shipped_first" (the default):
# the shipped textures (data\weapons\textures, or weapon_textures_folder) and the ones fetched into the toolkit data
# folder, then the game files; "game_first": the game files (loose folders, then archives), then the shipped ones;
# "game_only": the game files alone. A missing or partial shipped folder is normal: what it lacks comes from the game.
SOURCE_ORDERS = (("shipped_first", "Shipped and fetched textures first, then the game files"),
                 ("game_first", "Game files first, then shipped and fetched textures"),
                 ("game_only", "Game files only"))
FETCHED = "weapon_textures"       # in the toolkit data folder: textures fetched from the game ahead of time
ENV = {"game_data_folder": "FO4_GAME_DATA", "mesh_folders": "FO4_MESH_SOURCES", "texture_folders": "FO4_TEXTURE_SOURCES",
       "archives": "FO4_ARCHIVES", "mod_folders": "FO4_MOD_FOLDERS", "animation_folder": "FO4_ANIMATION_DATA",
       "advanced_skeleton_mel": "FO4_AS_MEL", "rig_tools_folder": "FO4_RIG_TOOLS", "rig_folder": "FO4RIG_ROOT",
       "weapon_textures_folder": "FO4_WEAPON_TEXTURES", "texture_source_order": "FO4_TEXTURE_SOURCE_ORDER"}
NOT_STORED = ("rig_folder", "weapon_textures_folder", "texture_source_order")     # found each time, never written by detection
INSTALL_SETTINGS = "fo4_install_settings.json"            # the installer's defaults, in hax_exporter_data
PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
LABELS = {"game_data_folder": "Fallout 4 Data folder", "mesh_folders": "Extracted mesh folders",
          "texture_folders": "Extracted material and texture folders", "archives": "More .ba2 archives",
          "mod_folders": "Mod folders (props)", "animation_folder": "Extracted vanilla animations",
          "advanced_skeleton_mel": "AdvancedSkeleton.mel", "rig_tools_folder": "Rig tools folder", "rig_folder": "FO4 rig folder",
          "weapon_textures_folder": "Shipped weapon textures", "texture_source_order": "Weapon texture source order"}
HINTS = {"game_data_folder": "Pick the Data folder inside your Fallout 4 install, the one that holds Fallout4.esm.",
         "mesh_folders": "Optional: folders where you extracted meshes (each holds a Meshes folder).",
         "texture_folders": "Optional: folders where you extracted materials and textures.",
         "archives": "Optional: more .ba2 files to search, for example a mod's archives.",
         "mod_folders": "Optional: single mod folders with prop meshes and their plugins.",
         "animation_folder": "Optional: a folder of extracted vanilla animations (it holds Meshes\\Actors).",
         "advanced_skeleton_mel": "Pick AdvancedSkeleton.mel in the folder you unzipped AdvancedSkeleton to.",
         "rig_tools_folder": "Only when the rig's tools folder is not beside the rig file: pick the folder with fo4_rig_tools.py.",
         "rig_folder": "Pick the folder that holds FO4_AdvancedSkeleton_Rig.ma (scenes find the rig through FO4RIG_ROOT).",
         "weapon_textures_folder": "Only when the shipped weapon textures are not inside the package: pick their textures folder.",
         "texture_source_order": "Shipped first (default), game files first, or game files only. A package without the shipped "
                                 "textures (the Lite form) reads the game files either way."}


# --------------------------------------------------------------------------- data folder

def _maya_user_dir():
    try:
        import maya.cmds as cmds
        return cmds.internalVar(userAppDir=True)
    except Exception:
        return None


def documents_folder():
    """The user's Documents folder (the Windows known folder, so a moved Documents is found)."""
    if sys.platform == "win32":
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(1024)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
                return buf.value
        except Exception:
            pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def maya_app_folder():
    """Maya's user folder: Maya's own answer when Maya runs, else MAYA_APP_DIR, else Documents\\maya."""
    return _maya_user_dir() or os.environ.get("MAYA_APP_DIR", "").strip() or os.path.join(documents_folder(), "maya")


def data_folder():
    env = os.environ.get("FO4_TOOLKIT_DATA", "").strip()
    if env:
        return env
    try:
        import maya.cmds as cmds
        if cmds.optionVar(exists=DATA_VAR):
            v = cmds.optionVar(q=DATA_VAR)
            if v:
                return v
    except Exception:
        pass
    return os.path.join(maya_app_folder(), "fo4_toolkit")


def set_data_folder(path):
    """Remember a new toolkit data folder (optionVar). Existing files are not moved."""
    import maya.cmds as cmds
    cmds.optionVar(stringValue=(DATA_VAR, path or ""))
    return data_folder()


def texture_cache_folder(create=True):
    p = os.environ.get("FO4_TEXTURE_CACHE", "").strip() or os.path.join(data_folder(), "texcache")
    if create:
        os.makedirs(p, exist_ok=True)
    return p


def fetched_textures_folder(create=False):
    """Weapon textures fetched from the game ahead of time (the weapon browser's Fetch buttons): weapon_textures in the
    toolkit data folder, the same layout as the shipped folder. A reinstall never touches it."""
    p = os.path.join(data_folder(), FETCHED)
    if create:
        os.makedirs(p, exist_ok=True)
    return p


def texture_source_order():
    """The texture_source_order setting, one of SOURCE_ORDERS' keys (an unknown value counts as the default)."""
    v = (location("texture_source_order") or "").strip().lower()
    return v if v in [k for k, _l in SOURCE_ORDERS] else "shipped_first"


def folder_size(folder):
    """(files, bytes) below folder; (0, 0) when it does not exist."""
    n = size = 0
    for d, _ds, fs in os.walk(folder):
        for f in fs:
            try:
                size += os.path.getsize(os.path.join(d, f))
                n += 1
            except OSError:
                pass
    return n, size


def clear_texture_cache():
    """Delete every file in the texture cache (converted textures; the tools make them again when needed). Returns
    (files, bytes) removed. The fetched and shipped textures are not touched."""
    import shutil
    folder = texture_cache_folder(create=False)
    n, size = folder_size(folder)
    if os.path.isdir(folder):
        shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder, exist_ok=True)
    return n, size


def weapon_library_folder(create=True):
    p = os.path.join(data_folder(), "weapon_library")
    if create:
        os.makedirs(p, exist_ok=True)
    return p


# --------------------------------------------------------------------------- settings file

def settings_path():
    return os.path.join(data_folder(), SETTINGS_FILE)


def load_settings():
    """The settings file as a dict ({} when it does not exist or does not parse)."""
    try:
        with open(settings_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(data):
    path = settings_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
    os.replace(tmp, path)


# --------------------------------------------------------------------------- toolkit text size

UI_TEXT_SCALE_KEY = "ui_text_scale"
UI_TEXT_SCALE_DEFAULT = 1.5          # the user asked for text about half again as big as the toolkit's first size
UI_TEXT_SCALE_RANGE = (0.8, 2.5)
UI_TEXT_SCALE_STEP = 0.05


def clean_ui_text_scale(value):
    """value as a text scale: a number in UI_TEXT_SCALE_RANGE on the UI_TEXT_SCALE_STEP grid, else the default."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return UI_TEXT_SCALE_DEFAULT
    if v != v or v in (float("inf"), float("-inf")):
        return UI_TEXT_SCALE_DEFAULT
    lo, hi = UI_TEXT_SCALE_RANGE
    v = min(hi, max(lo, v))
    return round(round(v / UI_TEXT_SCALE_STEP) * UI_TEXT_SCALE_STEP, 2)


def ui_text_scale():
    """The F4 Toolkit's text size, a factor of the toolkit's base size (settings.json, key ui_text_scale)."""
    return clean_ui_text_scale(load_settings().get(UI_TEXT_SCALE_KEY, UI_TEXT_SCALE_DEFAULT))


def set_ui_text_scale(value):
    """Store the toolkit's text size in settings.json. Returns the stored value (cleaned)."""
    v = clean_ui_text_scale(value)
    data = load_settings()
    data[UI_TEXT_SCALE_KEY] = v
    save_settings(data)
    return v


LAST_FOLDERS_KEY = "last_folders"


def last_folder(field):
    """The folder a file dialog of this field (for example "hkx_import") last picked from, when it still exists, else the
    extracted vanilla animations folder for HKX fields, else ""."""
    v = (load_settings().get(LAST_FOLDERS_KEY) or {})
    v = v.get(field) if isinstance(v, dict) else None
    if isinstance(v, str) and v and os.path.isdir(v):
        return v
    if "hkx" in field:
        try:
            anim = location("animation_folder", detect=False)
        except Exception:
            anim = ""
        if anim and os.path.isdir(anim):
            return anim
    return ""


def set_last_folder(field, folder):
    """Remember the folder a file dialog of this field picked from (settings.json, last_folders)."""
    if not folder:
        return
    data = load_settings()
    folders = data.get(LAST_FOLDERS_KEY)
    folders = dict(folders) if isinstance(folders, dict) else {}
    folders[str(field)] = os.path.normpath(folder)
    data[LAST_FOLDERS_KEY] = folders
    save_settings(data)


def widget_text_scale(widget):
    """The text scale of the F4 Toolkit window a widget lives in (its root carries the dynamic property f4TextScale),
    or 1.0 for a widget outside the toolkit. Dialogs this module opens size themselves by it."""
    w = widget
    while w is not None:
        try:
            v = w.property("f4TextScale")
        except Exception:
            v = None
        if v:
            return float(v)
        try:
            w = w.parentWidget()
        except Exception:
            w = None
    return 1.0


def _clean(key, value):
    if key in LIST_KEYS:
        if isinstance(value, str):
            value = value.split(";")
        out = []
        for v in value or []:
            v = str(v).strip()
            v = os.path.normpath(v) if v else ""
            if v and os.path.normcase(v) not in [os.path.normcase(x) for x in out]:
                out.append(v)
        return out
    value = str(value or "").strip()
    return os.path.normpath(value) if value else ""


def set_location(key, value):
    """Store a location in the settings file. An empty value is stored too: detection then leaves it alone."""
    if key not in KEYS:
        raise KeyError("unknown location %r; known: %s" % (key, ", ".join(KEYS)))
    data = load_settings()
    data[key] = _clean(key, value)
    data["detected"] = [k for k in data.get("detected", []) if k != key]
    save_settings(data)
    return data[key]


def redetect(keys=None):
    """Run detection again for these locations (all by default) and store what it finds."""
    keys = list(keys or KEYS)
    data = load_settings()
    for key in keys:
        data.pop(key, None)
    save_settings(data)
    _EXTRACTED.clear()
    return {k: location(k) for k in keys}


def location(key, detect=True):
    """A location: text for TEXT_KEYS, a list for LIST_KEYS. Environment first, then the settings
    file, then detection (stored in the settings file once). Missing values give "" or []."""
    if key not in KEYS:
        raise KeyError("unknown location %r" % key)
    env = os.environ.get(ENV[key], "")
    if env.strip():
        return _clean(key, env)
    data = load_settings()
    if key in data:
        return _clean(key, data[key])
    defaults = install_defaults()
    if defaults.get(key):
        return _clean(key, defaults[key])
    if key in NOT_STORED:
        return _clean(key, DETECT[key]())
    if not detect or os.environ.get("FO4_NO_DETECT", "").strip() == "1":
        return [] if key in LIST_KEYS else ""
    value = _clean(key, DETECT[key]())
    try:
        data = load_settings()
        if key not in data:
            data[key] = value
            data["detected"] = sorted(set(data.get("detected", [])) | {key})
            data.setdefault("detected_on", datetime.date.today().isoformat())
            save_settings(data)
    except OSError:
        pass
    return value


def install_defaults():
    """The installer's defaults, {} when there are none: hax_exporter_data\\fo4_install_settings.json, two
    folders above this package when it is installed (hax_exporter_data\\fo4\\maya_fo4)."""
    path = os.path.join(os.path.dirname(os.path.dirname(PACKAGE_DIR)), INSTALL_SETTINGS)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def detect_rig_folder():
    """The project layout: the folder that holds this package's hax_fo4 folder and FO4_AdvancedSkeleton_Rig.ma."""
    folder = os.path.dirname(os.path.dirname(PACKAGE_DIR))
    return folder if os.path.isfile(os.path.join(folder, "FO4_AdvancedSkeleton_Rig.ma")) else ""


def detect_weapon_textures():
    """data\\weapons\\textures inside this package, when the install copied them."""
    folder = os.path.join(PACKAGE_DIR, "data", "weapons", "textures")
    return folder if os.path.isdir(folder) else ""


def locations(detect=True):
    return {k: location(k, detect) for k in KEYS}


def where(key):
    """Where a location's value comes from: "environment NAME", "settings file", "detected" or "unset"."""
    if os.environ.get(ENV[key], "").strip():
        return "environment %s" % ENV[key]
    data = load_settings()
    if not data.get(key) and install_defaults().get(key):
        return "installer"
    if not data.get(key):
        return "detected" if key in NOT_STORED and location(key) else "unset"
    return "detected" if key in data.get("detected", []) else "settings file"


def missing_message(keys, purpose):
    """One actionable sentence when every one of `keys` is unset or points nowhere, else "".

    purpose says what fails, for example "weapon meshes and textures cannot load"."""
    for k in keys:
        v = location(k)
        vals = v if isinstance(v, list) else ([v] if v else [])
        if any(os.path.exists(x) for x in vals):
            return ""
    first = keys[0]
    return "%s is not set, so %s. %s Press Locations to set it (saved in %s)." % (
        LABELS[first], purpose, HINTS[first], settings_path())


# --------------------------------------------------------------------------- detection

def _fixed_drives():
    if sys.platform != "win32":
        return []
    out = []
    try:
        import ctypes
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        for i, letter in enumerate(string.ascii_uppercase):
            if mask & (1 << i):
                root = letter + ":\\"
                if ctypes.windll.kernel32.GetDriveTypeW(root) == 3:        # DRIVE_FIXED
                    out.append(root)
    except Exception:
        pass
    return out


def _registry_values(paths):
    """[(hive name, key, value name)] -> the string values that exist, in order."""
    out = []
    try:
        import winreg
    except ImportError:
        return out
    for hive, key, name in paths:
        try:
            with winreg.OpenKey(getattr(winreg, hive), key) as k:
                v = winreg.QueryValueEx(k, name)[0]
                if isinstance(v, str) and v.strip() and v not in out:
                    out.append(v)
        except OSError:
            pass
    return out


def steam_libraries():
    """Steam library folders from libraryfolders.vdf of the Steam install the registry names."""
    roots = _registry_values([("HKEY_CURRENT_USER", r"Software\Valve\Steam", "SteamPath"),
                              ("HKEY_LOCAL_MACHINE", r"SOFTWARE\Valve\Steam", "InstallPath"),
                              ("HKEY_LOCAL_MACHINE", r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath")])
    libs = []
    for root in roots:
        root = os.path.normpath(root)
        if os.path.normcase(root) not in [os.path.normcase(x) for x in libs]:
            libs.append(root)
        try:
            with open(os.path.join(root, "steamapps", "libraryfolders.vdf"), "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        for m in re.finditer(r'"path"\s+"([^"]+)"', text):
            p = os.path.normpath(m.group(1).replace("\\\\", "\\"))
            if os.path.normcase(p) not in [os.path.normcase(x) for x in libs]:
                libs.append(p)
    return libs


def mo2_instances(game="fallout4"):
    """[{"ini", "game_path", "mods"}] of the Mod Organizer 2 installs set up for a game.

    MO2 registers every install that handles nxm links in %LOCALAPPDATA%\\ModOrganizer\\nxmhandler.ini;
    a portable install keeps ModOrganizer.ini beside ModOrganizer.exe, a global instance in
    %LOCALAPPDATA%\\ModOrganizer\\<instance>\\. The ini names the game folder and the mods folder."""
    out = []
    local = os.environ.get("LOCALAPPDATA", "")
    if not local:
        return out
    inis = []
    try:
        with open(os.path.join(local, "ModOrganizer", "nxmhandler.ini"), "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        entries = {}
        for m in re.finditer(r"^(\d+)\\(games|executable)=(.*)$", text, re.M):
            entries.setdefault(m.group(1), {})[m.group(2)] = m.group(3).strip().strip('"')
        for e in entries.values():
            games = [g.strip().strip('"').lower() for g in e.get("games", "").split(",")]
            exe = e.get("executable", "").replace("\\\\", "\\")
            if game in games and exe.lower().endswith("modorganizer.exe"):
                inis.append(os.path.join(os.path.dirname(exe), "ModOrganizer.ini"))
    except OSError:
        pass
    try:
        for name in os.listdir(os.path.join(local, "ModOrganizer")):
            p = os.path.join(local, "ModOrganizer", name, "ModOrganizer.ini")
            if os.path.isfile(p):
                inis.append(p)
    except OSError:
        pass
    for ini in inis:
        try:
            with open(ini, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue

        def val(name, text=text):
            m = re.search(r"^%s=(.*)$" % name, text, re.M)
            if not m:
                return ""
            v = re.sub(r"^@ByteArray\((.*)\)$", r"\1", m.group(1).strip())
            return v.replace("\\\\", "\\").strip('"')

        if val("gameName").replace(" ", "").lower() != game:
            continue
        base = val("base_directory").replace("%BASE_DIR%", os.path.dirname(ini)) or os.path.dirname(ini)
        mods = val("mod_directory").replace("%BASE_DIR%", base) or os.path.join(base, "mods")
        out.append({"ini": ini, "game_path": val("gamePath"), "mods": mods})
    return out


# --------------------------------------------------------------------------- moved folders

# Settings key: {folder as a scene, a library entry or a .f4weapon file recorded it: where it is on this computer}.
# fix_texture_paths and the .f4weapon import write it when they find a folder again, so the next scene or weapon with
# the same old path is found at once.
MOVED_KEY = "moved_folders"


def _same(a, b):
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def _under(path, root):
    """True when path is root or lies below it (slashes and case do not matter)."""
    n, r = os.path.normcase(os.path.normpath(path)), os.path.normcase(os.path.normpath(root))
    return n == r or n.startswith(r.rstrip("\\/") + os.sep)


def moved_folders():
    data = load_settings().get(MOVED_KEY)
    return dict(data) if isinstance(data, dict) else {}


def remember_moved_folder(old, new):
    """Store that the folder recorded as old is new on this computer. Returns True when the settings changed."""
    if not old or not new or _same(old, new):
        return False
    data = load_settings()
    moves = data.get(MOVED_KEY) if isinstance(data.get(MOVED_KEY), dict) else {}
    for k in list(moves):
        if _same(k, old):
            if _same(moves[k], new):
                return False
            del moves[k]
    moves[os.path.normpath(old)] = os.path.normpath(new)
    data[MOVED_KEY] = moves
    save_settings(data)
    return True


def moved_folder_candidates(folder):
    """Where a folder recorded on another computer, or before a drive or mod manager moved, may be now, in order:
    a move remembered in the settings (the folder or one above it), the same path on every fixed drive, then a folder
    of the same name in the mods folder of every Mod Organizer 2 install for Fallout 4 and beside every mod_folders
    entry. The folder itself is not in the list; the candidates are not checked."""
    if not folder:
        return []
    n = os.path.normpath(folder)
    out = []

    def add(p):
        if p and not _same(p, n) and not any(_same(p, x) for x in out):
            out.append(os.path.normpath(p))
    for old, new in moved_folders().items():
        if _under(n, old):
            add(os.path.normpath(new) + n[len(os.path.normpath(old)):])
    drive, rest = os.path.splitdrive(n)
    rest = rest.lstrip("\\/")
    if drive and rest:
        for d in _fixed_drives():
            add(os.path.join(d, rest))
    name = os.path.basename(n)
    if name:
        parents = []
        try:
            parents += [i["mods"] for i in mo2_instances() if i.get("mods")]
        except Exception:
            pass
        try:
            parents += [os.path.dirname(f) for f in location("mod_folders", detect=False)]
        except Exception:
            pass
        for p in parents:
            add(os.path.join(p, name))
    return out


def find_moved_folder(folder):
    """The folder when it exists, else the first of moved_folder_candidates() that exists, else None."""
    if not folder:
        return None
    if os.path.isdir(folder):
        return folder
    for c in moved_folder_candidates(folder):
        if os.path.isdir(c):
            return c
    return None


def _is_game_data(folder):
    return bool(folder) and os.path.isfile(os.path.join(folder, "Fallout4.esm"))


def detect_game_data():
    """The first Fallout 4 Data folder that holds Fallout4.esm: registry, Steam libraries, MO2 installs."""
    cands = []
    for p in _registry_values([("HKEY_LOCAL_MACHINE", r"SOFTWARE\WOW6432Node\Bethesda Softworks\Fallout4", "Installed Path"),
                               ("HKEY_LOCAL_MACHINE", r"SOFTWARE\Bethesda Softworks\Fallout4", "Installed Path"),
                               ("HKEY_LOCAL_MACHINE", r"SOFTWARE\WOW6432Node\GOG.com\Games\1998527297", "path"),
                               ("HKEY_LOCAL_MACHINE", r"SOFTWARE\GOG.com\Games\1998527297", "path")]):
        cands.append(os.path.join(p, "Data"))
    for lib in steam_libraries():
        cands.append(os.path.join(lib, "steamapps", "common", "Fallout 4", "Data"))
    for inst in mo2_instances():
        if inst["game_path"]:
            cands.append(os.path.join(inst["game_path"], "Data"))
    for c in cands:
        if _is_game_data(c):
            return os.path.normpath(c)
    return ""


_SOURCE_NAME = re.compile(r"fallout\s*4|\bfo4\b", re.I)


def _subfolders(folder):
    try:
        return {n.lower(): os.path.join(folder, n) for n in os.listdir(folder) if os.path.isdir(os.path.join(folder, n))}
    except OSError:
        return {}


def extracted_sources():
    """{"mesh": [...], "texture": [...], "animation": [...]}: folders of extracted game files at the top
    of each fixed drive whose name holds Fallout 4, Fallout4 or FO4. A folder counts when it holds
    meshes\\weapons (mesh), materials or textures (texture), or meshes\\actors\\character\\animations
    (animation), directly or inside a Data folder."""
    out = {"mesh": [], "texture": [], "animation": []}
    for drive in _fixed_drives():
        for name, path in sorted(_subfolders(drive).items()):
            if not _SOURCE_NAME.search(name):
                continue
            for root in (path, _subfolders(path).get("data")):
                if not root:
                    continue
                subs = _subfolders(root)
                meshes = _subfolders(subs["meshes"]) if "meshes" in subs else {}
                if "weapons" in meshes:
                    out["mesh"].append(root)
                if "actors" in meshes:
                    character = _subfolders(meshes["actors"]).get("character")
                    if character and "animations" in _subfolders(character):
                        out["animation"].append(root)
                if "materials" in subs or "textures" in subs:
                    out["texture"].append(root)
    return out


_EXTRACTED = {}


def _extracted(kind):
    if "v" not in _EXTRACTED:
        _EXTRACTED["v"] = extracted_sources()
    return _EXTRACTED["v"][kind]


# Prop mods whose meshes the shipped ANIO table names (data\weapons\anio_models.json).
KNOWN_PROP_MODS = ("Immersive Animation Framework", "Immersive Animation Framework - Chem Reanimations")


def detect_mod_folders():
    """The known prop mods in the mods folder of every MO2 install set up for Fallout 4."""
    out = []
    for inst in mo2_instances():
        for name in KNOWN_PROP_MODS:
            p = os.path.join(inst["mods"], name)
            if os.path.isdir(p) and p not in out:
                out.append(p)
    return out


def _as_from_maya():
    """AdvancedSkeleton.mel where Maya already knows it: the file its loaded procedures came from,
    or the copy on Maya's script path."""
    try:
        import maya.mel as mel
    except Exception:
        return ""
    for what in ('whatIs "AdvancedSkeleton"', 'whatIs "asMappingUIFunction"', 'whatIs "AdvancedSkeleton.mel"'):
        try:
            text = mel.eval(what) or ""
        except Exception:
            continue
        m = re.search(r"found in:\s*(.+)$", text)
        if not m:
            continue
        p = m.group(1).strip()
        if p.lower().endswith(".mel") and os.path.isfile(p):
            folder = os.path.dirname(p)
            for cand in (os.path.join(folder, "AdvancedSkeleton.mel"), os.path.join(os.path.dirname(folder), "AdvancedSkeleton.mel")):
                if os.path.isfile(cand):
                    return os.path.normpath(cand)
    return ""


def _maya_version_folders(base, leaf):
    try:
        return [os.path.join(base, v, *leaf) for v in sorted(os.listdir(base), reverse=True) if v[:4].isdigit()]
    except OSError:
        return []


def _shelf_folders():
    out = []
    try:
        import maya.cmds as cmds
        out.append(os.path.join(cmds.internalVar(userPrefDir=True), "shelves"))
    except Exception:
        pass
    for base in (maya_app_folder(), os.path.join(documents_folder(), "maya")):
        out += _maya_version_folders(base, ("prefs", "shelves"))
    return out


_SHELF_SOURCE = re.compile(r'source\s+\\?"([^"]*?AdvancedSkeleton\.mel)\\?"', re.I)


def detect_advanced_skeleton():
    p = _as_from_maya()
    if p:
        return p
    # The copy the toolkit downloaded itself (maya_fo4.as_install), in the toolkit data folder.
    try:
        for name in sorted(os.listdir(data_folder()), reverse=True):
            cand = os.path.join(data_folder(), name, "AdvancedSkeleton.mel")
            if name.startswith("AdvancedSkeleton_v") and not name.endswith(".unpacking") and os.path.isfile(cand):
                return os.path.normpath(cand)
    except OSError:
        pass
    folders = [x for x in os.environ.get("MAYA_SCRIPT_PATH", "").split(os.pathsep) if x]
    try:
        import maya.cmds as cmds
        folders += [cmds.internalVar(userScriptDir=True), os.path.join(cmds.internalVar(userAppDir=True), "scripts")]
    except Exception:
        pass
    for base in (maya_app_folder(), os.path.join(documents_folder(), "maya")):
        folders += [os.path.join(base, "scripts")] + _maya_version_folders(base, ("scripts",))
    for f in folders:
        for cand in (os.path.join(f, "AdvancedSkeleton.mel"), os.path.join(f, "AdvancedSkeleton", "AdvancedSkeleton.mel")):
            if os.path.isfile(cand):
                return os.path.normpath(cand)
    for shelves in _shelf_folders():
        try:
            names = sorted(os.listdir(shelves))
        except OSError:
            continue
        for n in names:
            if not n.lower().endswith(".mel"):
                continue
            try:
                with open(os.path.join(shelves, n), "r", encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
            except OSError:
                continue
            for m in _SHELF_SOURCE.finditer(text):
                cand = m.group(1).replace("\\\\", "\\")
                if os.path.isfile(cand):
                    return os.path.normpath(cand)
    return ""


DETECT = {
    "game_data_folder": detect_game_data,
    "mesh_folders": lambda: _extracted("mesh"),
    "texture_folders": lambda: _extracted("texture"),
    "archives": lambda: [],
    "mod_folders": detect_mod_folders,
    "animation_folder": lambda: (_extracted("animation") or [""])[0],
    "advanced_skeleton_mel": detect_advanced_skeleton,
    "rig_tools_folder": lambda: "",
    "rig_folder": detect_rig_folder,
    "weapon_textures_folder": detect_weapon_textures,
    "texture_source_order": lambda: "shipped_first",
}


# --------------------------------------------------------------------------- the rig's tools folder

def rig_tools_candidates(namespace=None):
    """Folders that may hold fo4_rig_tools.py, best first: the setting (or FO4_RIG_TOOLS), then for each
    rig in the scene (only the one in `namespace` when given) fo4RigInfo.toolsFolder when the rig records
    one, and a tools folder beside or one level above the file the rig comes from (its reference file,
    else the open scene), then the same two places next to the open scene."""
    out = []
    v = location("rig_tools_folder", detect=False)
    if v:
        out.append(v)
    rig = location("rig_folder")
    if rig:
        out.append(os.path.join(rig, "tools"))     # the rig folder's own tools, when rig_tools_folder is unset or wrong
    try:
        import maya.cmds as cmds
        infos = cmds.ls("fo4RigInfo", "*:fo4RigInfo", recursive=True) or []
    except Exception:
        return out
    if namespace is not None:
        ns = namespace.rstrip(":")
        infos = [i for i in infos if (i.rsplit(":", 1)[0] if ":" in i else "") == ns]
    scene = cmds.file(q=True, sceneName=True) or ""
    for info in infos:
        f = ""
        try:
            if cmds.referenceQuery(info, isNodeReferenced=True):
                f = cmds.referenceQuery(info, filename=True, withoutCopyNumber=True)
        except Exception:
            f = ""
        f = f or scene
        if not f:
            continue
        d = os.path.dirname(f)
        if cmds.attributeQuery("toolsFolder", node=info, exists=True):
            rel = cmds.getAttr(info + ".toolsFolder") or ""
            if rel:
                out.append(rel if os.path.isabs(rel) else os.path.join(d, rel))
        out += [os.path.join(d, "tools"), os.path.join(os.path.dirname(d), "tools")]
    if scene:
        out += [os.path.join(os.path.dirname(scene), "tools"), os.path.join(os.path.dirname(os.path.dirname(scene)), "tools")]
    seen = []
    for f in out:
        f = os.path.normpath(f)
        if os.path.normcase(f) not in [os.path.normcase(s) for s in seen]:
            seen.append(f)
    return seen


def find_rig_tools(namespace=None):
    """The rig's fo4_rig_tools module from the first candidate folder that has it, or None. A module
    already loaded from one of the candidates (or loaded at all, when there is no candidate) is reused."""
    cands = rig_tools_candidates(namespace)
    loaded = sys.modules.get("fo4_rig_tools")
    if loaded is not None and getattr(loaded, "__file__", None):
        here = os.path.normcase(os.path.dirname(os.path.abspath(loaded.__file__)))
        if not cands or here in [os.path.normcase(os.path.abspath(c)) for c in cands]:
            return loaded
    for folder in cands:
        path = os.path.join(folder, "fo4_rig_tools.py")
        if not os.path.isfile(path):
            continue
        import importlib.util
        spec = importlib.util.spec_from_file_location("fo4_rig_tools", path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules["fo4_rig_tools"] = mod
        try:
            spec.loader.exec_module(mod)
        except Exception:
            if loaded is not None:
                sys.modules["fo4_rig_tools"] = loaded
            else:
                sys.modules.pop("fo4_rig_tools", None)
            continue
        mod.__fo4_loaded_mtimes__ = _py_mtimes(folder)      # what was on disk when it loaded (rig_tools_changed)
        return mod
    return loaded if loaded is not None and getattr(loaded, "__file__", None) else None


def _py_mtimes(folder):
    out = {}
    try:
        for f in os.listdir(folder):
            if f.endswith(".py"):
                try:
                    out[f] = os.path.getmtime(os.path.join(folder, f))
                except OSError:
                    pass
    except OSError:
        pass
    return out


def rig_tools_changed():
    """The rig tools' .py files that changed on disk since fo4_rig_tools was loaded (names), [] when none or not loaded.
    The toolkit offers Reload for them (the AS Mirror fix of 2026-11-16 changed only fo4_rig_tools.py)."""
    mod = sys.modules.get("fo4_rig_tools")
    then = getattr(mod, "__fo4_loaded_mtimes__", None)
    f = getattr(mod, "__file__", None)
    if not then or not f:
        return []
    now = _py_mtimes(os.path.dirname(os.path.abspath(f)))
    return sorted(n for n, t in now.items() if n in then and abs(t - then[n]) > 1e-6 or n not in then)


def rig_tools_missing_message(namespace=None):
    looked = rig_tools_candidates(namespace)
    return ("The rig's tools (fo4_rig_tools.py) were not found. Looked in: %s. Keep the rig's tools folder beside "
            "the rig file, or set '%s' with Locations." % ("; ".join(looked) or "nothing (no rig in the scene)",
                                                           LABELS["rig_tools_folder"]))


# --------------------------------------------------------------------------- a small dialog

def show_locations_dialog(parent=None, keys=None):
    """A modal dialog to read and change the locations. Returns True when the user saved."""
    from PySide6 import QtWidgets
    keys = list(keys or KEYS)
    scale = widget_text_scale(parent)        # opened from the F4 Toolkit: its text size (the font comes from its style sheet)
    dlg = QtWidgets.QDialog(parent)
    dlg.setWindowTitle("Fallout 4 tools: locations")
    lay = QtWidgets.QVBoxLayout(dlg)
    note = QtWidgets.QLabel("Saved in %s, outside the installed tools, so a reinstall keeps it. Separate several folders "
                            "with a semicolon. An empty field stays empty; Detect again looks for it." % settings_path())
    note.setWordWrap(True)
    lay.addWidget(note)
    form = QtWidgets.QFormLayout()
    lay.addLayout(form)
    fields = {}
    for k in keys:
        v = location(k)
        if k == "texture_source_order":
            combo = QtWidgets.QComboBox()
            for key, label in SOURCE_ORDERS:
                combo.addItem(label, key)
            combo.setCurrentIndex(max(0, [key for key, _l in SOURCE_ORDERS].index(texture_source_order())))
            combo.setToolTip("%s Source: %s." % (HINTS[k], where(k)))
            combo.text = lambda c=combo: c.currentData()
            combo.setText = lambda value, c=combo: c.setCurrentIndex(max(0, c.findData(value or "shipped_first")))
            form.addRow(LABELS[k], combo)
            fields[k] = combo
            continue
        edit = QtWidgets.QLineEdit(";".join(v) if isinstance(v, list) else v)
        edit.setToolTip("%s Source: %s." % (HINTS[k], where(k)))
        pick = QtWidgets.QPushButton("...")
        # As narrow as its own text and padding allow, at any text size (a fixed 28 pixels cut the dots at large text).
        pick.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)

        def browse(_=False, key=k, field=edit):
            if key == "advanced_skeleton_mel":
                p, _f = QtWidgets.QFileDialog.getOpenFileName(dlg, LABELS[key], field.text(), "MEL (AdvancedSkeleton.mel)")
            elif key == "archives":
                p, _f = QtWidgets.QFileDialog.getOpenFileName(dlg, LABELS[key], "", "Archives (*.ba2)")
            else:
                p = QtWidgets.QFileDialog.getExistingDirectory(dlg, LABELS[key], field.text().split(";")[0])
            if p:
                field.setText((field.text().strip() + ";" + p) if (key in LIST_KEYS and field.text().strip()) else p)

        pick.clicked.connect(browse)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(edit)
        row.addWidget(pick)
        form.addRow(LABELS[k], row)
        fields[k] = edit
    cache_row = QtWidgets.QHBoxLayout()
    cache_label = QtWidgets.QLabel()

    def show_cache():
        n, size = folder_size(texture_cache_folder(create=False))
        fn, fsize = folder_size(fetched_textures_folder())
        cache_label.setText("Texture cache: %d files, %.1f MB (%s). Fetched textures: %d files, %.1f MB."
                            % (n, size / 1048576.0, texture_cache_folder(create=False), fn, fsize / 1048576.0))

    def clear_cache():
        n, size = clear_texture_cache()
        show_cache()
        cache_label.setText(cache_label.text() + " Cleared %d files, %.1f MB." % (n, size / 1048576.0))
    clear = QtWidgets.QPushButton("Clear texture cache")
    clear.setToolTip("Delete the converted textures in the cache. The tools convert them again when a weapon needs them. "
                     "Fetched and shipped textures stay.")
    clear.clicked.connect(clear_cache)
    cache_label.setWordWrap(True)
    cache_row.addWidget(cache_label, 1)
    cache_row.addWidget(clear)
    lay.addLayout(cache_row)
    show_cache()
    buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Save | QtWidgets.QDialogButtonBox.Cancel)
    again = buttons.addButton("Detect again", QtWidgets.QDialogButtonBox.ResetRole)

    def detect_again():
        for k, v in redetect(keys).items():
            fields[k].setText(";".join(v) if isinstance(v, list) else v)

    again.clicked.connect(detect_again)
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    lay.addWidget(buttons)
    width = int(round(760 * scale))
    try:
        screen = (parent.screen() if parent is not None else dlg.screen()).availableGeometry()
        width = min(width, int(screen.width() * 0.9))
    except Exception:
        pass
    dlg.resize(max(width, dlg.minimumSizeHint().width()), dlg.sizeHint().height())
    if dlg.exec() != QtWidgets.QDialog.Accepted:
        return False
    for k, edit in fields.items():
        set_location(k, edit.text())
    return True


if __name__ == "__main__":
    for k, v in locations().items():
        print("%-22s %-28s %s" % (k, where(k), v))
    print("settings file:", settings_path())
