"""Download and set up AdvancedSkeleton when the computer has none.

    from maya_fo4 import as_install
    as_install.found()          # AdvancedSkeleton.mel the toolkit would use, or ""
    as_install.install()        # download the tested version, unpack it, remember it; returns AdvancedSkeleton.mel
    as_install.use_existing(path)   # remember an AdvancedSkeleton.mel the user already has
    as_install.add_shelf_buttons(mel, shelf="AdvancedSkeleton")   # the five buttons AdvancedSkeleton's install.mel makes

The rig plays, imports and exports without AdvancedSkeleton. Its own tools need it: the picker and Selector, the
Control Panel, Mirror, and the MoCap Matcher the mocap retarget runs.

AdvancedSkeleton is not part of this toolkit and is not shipped with it. It is downloaded from its makers' site
(animationstudios.com.au) only when the user says yes. Its licence (eula.txt in the download): free for personal,
educational and non-commercial use; commercial use needs a licence from its makers.

The version is fixed to the one the rigs were built and tested with. The download is checked against that file's
SHA-256, so a changed or damaged file is refused instead of installed. It is unpacked into the toolkit's data folder
(<Documents>\\maya\\fo4_toolkit\\AdvancedSkeleton_v<version>), outside Maya's own folders, and the location
"advanced_skeleton_mel" is set to it. An AdvancedSkeleton the user already has is found first and never replaced.

Standard library only. Maya is needed only for the shelf buttons.
"""
import hashlib
import os
import shutil
import zipfile

from . import user_paths

VERSION = "6.945"
URL = "https://animationstudios.com.au/download/AdvancedSkeleton/AdvancedSkeleton_v%s/AdvancedSkeleton.zip" % VERSION
SHA256 = "2261edb4ea2e5191595d2a59d1651b947432b6676a978d0f27328c1bae405df5"
SIZE = 46632089                      # bytes, for the progress bar and the question
MAX_BYTES = 300 * 1024 * 1024        # a download larger than this is not AdvancedSkeleton
SITE = "https://animationstudios.com.au"
LICENCE = ("AdvancedSkeleton is made by Animation Studios (animationstudios.com.au), not by this toolkit. It is free for "
           "personal, educational and non-commercial use. Commercial use needs a licence from its makers.")
OFFER_KEY = "advanced_skeleton_offer"    # in the toolkit settings file: "declined" once the user said do not ask again


# The five buttons AdvancedSkeleton's own install.mel makes, in its order: (label, script relative to the folder of
# AdvancedSkeleton.mel, MEL run after sourcing it, icon relative to that folder).
BUTTONS = (
    ("AdvancedSkeleton", "AdvancedSkeleton.mel", "AdvancedSkeleton;", "AdvancedSkeletonFiles/icons/AS.png"),
    ("Selector:biped", "AdvancedSkeletonFiles/Selector/biped.mel", "", "AdvancedSkeletonFiles/icons/asBiped.png"),
    ("Selector:face", "AdvancedSkeletonFiles/Selector/face.mel", "", "AdvancedSkeletonFiles/icons/asFace.png"),
    ("picker", "AdvancedSkeletonFiles/picker/picker.mel", "", "AdvancedSkeletonFiles/picker/pickerFiles/icons/picker.png"),
    ("panel", "AdvancedSkeletonFiles/panel/panel.mel", "", "AdvancedSkeletonFiles/panel/panelFiles/icons/panel.png"),
)
DEFAULT_SHELF = "AdvancedSkeleton"
# AdvancedSkeleton's own update, for a copy older than one of its tools (the Control Panel came with 6.9).
UPDATE_HINT = ("Update AdvancedSkeleton: press its shelf button, open the About section, press Check For Updates, "
               "then Update.")


class InstallError(RuntimeError):
    pass


def managed_folder():
    """Where this module unpacks AdvancedSkeleton."""
    return os.path.join(user_paths.data_folder(), "AdvancedSkeleton_v%s" % VERSION)


def managed_mel():
    return os.path.join(managed_folder(), "AdvancedSkeleton.mel")


def found():
    """AdvancedSkeleton.mel as the toolkit finds it (the user's setting, Maya, the scripts folders, the shelf button,
    then the copy this module unpacked), or ""."""
    try:
        p = user_paths.location("advanced_skeleton_mel")
    except Exception:
        p = ""
    if p and os.path.isfile(p):
        return os.path.normpath(p)
    try:                                 # the stored answer is empty or stale: AS may have been installed since
        p = user_paths.detect_advanced_skeleton()
    except Exception:
        p = ""
    if p and os.path.isfile(p):
        return os.path.normpath(p)
    m = managed_mel()
    return os.path.normpath(m) if os.path.isfile(m) else ""


def offer_declined():
    try:
        return user_paths.load_settings().get(OFFER_KEY) == "declined"
    except Exception:
        return False


def set_offer_declined(declined=True):
    data = user_paths.load_settings()
    if declined:
        data[OFFER_KEY] = "declined"
    else:
        data.pop(OFFER_KEY, None)
    user_paths.save_settings(data)


def question_text():
    return ("The toolkit did not find AdvancedSkeleton.\n\n"
            "The rig plays, imports and exports without it. Its own tools need it: the picker and Selector, the Control "
            "Panel, Mirror, and the MoCap Matcher that the mocap retarget uses.\n\n"
            "Do you already have AdvancedSkeleton installed?\n"
            "- Yes: point the toolkit at your AdvancedSkeleton.mel.\n"
            "- No: download AdvancedSkeleton %s (%d MB) from animationstudios.com.au and set it up.\n\n%s"
            % (VERSION, round(SIZE / 1e6), LICENCE))


def check_mel(path):
    """Why path is not a usable AdvancedSkeleton.mel, or "" when it is."""
    if not path or not os.path.isfile(path):
        return "There is no file at %s." % path
    if os.path.basename(path).lower() != "advancedskeleton.mel":
        return "Pick the file named AdvancedSkeleton.mel, not %s." % os.path.basename(path)
    if not os.path.isdir(os.path.join(os.path.dirname(path), "AdvancedSkeletonFiles")):
        return ("%s has no AdvancedSkeletonFiles folder beside it. AdvancedSkeleton.mel needs the folder it was unpacked "
                "with." % path)
    return ""


def use_existing(path):
    """Remember an AdvancedSkeleton.mel the user already has (the location advanced_skeleton_mel). Raises InstallError
    with the reason when it is not usable. Returns the normalised path."""
    reason = check_mel(path)
    if reason:
        raise InstallError(reason)
    path = os.path.normpath(path)
    user_paths.set_location("advanced_skeleton_mel", path)
    return path


def download(dest, progress=None, url=URL, sha256=SHA256):
    """Download the zip to dest (a .part file beside it until complete). progress(fraction, text) may return False to
    cancel. Raises InstallError with the reason; nothing is left behind then."""
    import urllib.error
    import urllib.request
    part = dest + ".part"
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    digest = hashlib.sha256()
    done = 0
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "F4AnimationToolkit"})
        with urllib.request.urlopen(req, timeout=60) as resp, open(part, "wb") as fh:
            total = int(resp.headers.get("Content-Length") or SIZE)
            while True:
                chunk = resp.read(1 << 18)
                if not chunk:
                    break
                done += len(chunk)
                if done > MAX_BYTES:
                    raise InstallError("The download is larger than %d MB, which is not the AdvancedSkeleton this toolkit "
                                       "expects. Nothing was installed." % (MAX_BYTES >> 20))
                digest.update(chunk)
                fh.write(chunk)
                if progress and progress(min(0.9, 0.9 * done / max(total, 1)), "Downloading AdvancedSkeleton (%d of %d MB)"
                                         % (done >> 20, total >> 20)) is False:
                    raise InstallError("Cancelled. Nothing was installed.")
    except InstallError:
        _remove(part)
        raise
    except (urllib.error.URLError, OSError, ValueError) as e:
        _remove(part)
        raise InstallError("AdvancedSkeleton could not be downloaded from %s (%s). Check the internet connection, or get it "
                           "from %s, unzip it anywhere and set its AdvancedSkeleton.mel in Locations." % (url, e, SITE))
    if sha256 and digest.hexdigest() != sha256:
        _remove(part)
        raise InstallError("The downloaded file is not the AdvancedSkeleton %s this toolkit was tested with (its checksum "
                           "differs), so it was not installed. Get AdvancedSkeleton from %s, unzip it anywhere and set its "
                           "AdvancedSkeleton.mel in Locations." % (VERSION, SITE))
    os.replace(part, dest)
    return dest


def _remove(path):
    try:
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
        elif os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def unpack(zip_path, folder):
    """Unpack the zip into folder through a temporary folder beside it. Every entry must land inside the folder (no
    absolute path, no drive, no ..), and the result must hold AdvancedSkeleton.mel. Returns AdvancedSkeleton.mel."""
    tmp = folder + ".unpacking"
    _remove(tmp)
    try:
        with zipfile.ZipFile(zip_path) as z:
            root = os.path.realpath(tmp)
            for info in z.infolist():
                name = info.filename.replace("\\", "/")
                parts = [p for p in name.split("/") if p]
                if name.startswith("/") or ":" in name or ".." in parts:
                    raise InstallError("The AdvancedSkeleton zip holds an unsafe path (%s). Nothing was installed." % info.filename)
                target = os.path.realpath(os.path.join(tmp, *parts)) if parts else root
                if target != root and not target.startswith(root + os.sep):
                    raise InstallError("The AdvancedSkeleton zip holds a path outside its folder (%s). Nothing was installed."
                                       % info.filename)
            z.extractall(tmp)
        if not os.path.isfile(os.path.join(tmp, "AdvancedSkeleton.mel")):
            raise InstallError("The download does not hold AdvancedSkeleton.mel at its top level. Nothing was installed.")
        _remove(folder)
        os.replace(tmp, folder)
    except zipfile.BadZipFile as e:
        _remove(tmp)
        raise InstallError("The downloaded file is not a zip file (%s). Nothing was installed." % e)
    except InstallError:
        _remove(tmp)
        raise
    except OSError as e:                 # a full disk, a file another program holds
        _remove(tmp)
        raise InstallError("AdvancedSkeleton could not be unpacked (%s). Nothing was installed." % (e.strerror or e))
    return os.path.join(folder, "AdvancedSkeleton.mel")


def install(progress=None, log=None, zip_path=None):
    """Download (unless zip_path names a zip already on disk), unpack and remember AdvancedSkeleton. An install the
    user already has is returned as it is. Returns the path of AdvancedSkeleton.mel."""
    log = log or (lambda m: None)
    have = found()
    if have:
        log("AdvancedSkeleton is already there: %s" % have)
        return have
    folder = managed_folder()
    downloaded = None
    if not zip_path:
        downloaded = zip_path = download(os.path.join(user_paths.data_folder(), "AdvancedSkeleton_v%s.zip" % VERSION), progress)
    try:
        if progress:
            progress(0.92, "Unpacking AdvancedSkeleton")
        mel_path = unpack(zip_path, folder)
    finally:
        if downloaded:
            _remove(downloaded)
    user_paths.set_location("advanced_skeleton_mel", mel_path)
    if progress:
        progress(1.0, "AdvancedSkeleton is set up")
    log("AdvancedSkeleton %s unpacked to %s and set in Locations." % (VERSION, folder))
    return os.path.normpath(mel_path)


def valid_shelf_name(name):
    """A Maya shelf name: letters, digits and underscores, not starting with a digit."""
    import re
    return bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name or ""))


def _shelf_top():
    import maya.mel as mel
    return mel.eval("$f4as = $gShelfTopLevel")


def shelves():
    """The shelf names in Maya's shelf bar, in tab order."""
    import maya.cmds as cmds
    return list(cmds.tabLayout(_shelf_top(), query=True, childArray=True) or [])


def current_shelf():
    import maya.cmds as cmds
    return cmds.tabLayout(_shelf_top(), query=True, selectTab=True) or ""


def _slashes(text):
    """Forward slashes, one at a time, lower case: C:\\\\AS\\\\x.mel and C:/AS/x.mel compare equal."""
    import re
    return re.sub(r"/+", "/", (text or "").replace("\\", "/")).lower()


def _sourced(command):
    """The .mel paths a shelf command sources (quoted), as written."""
    import re
    return re.findall(r'source\s+"([^"]+\.mel)"', command or "", re.IGNORECASE)


def missing_buttons():
    """Labels of BUTTONS that no shelf has yet. A button counts as there when a shelf button's command sources a file
    ending in the same script path (any AdvancedSkeleton folder) that still exists; a button whose file is gone (an
    AdvancedSkeleton deleted since) does not count. Returns None when the shelves could not be read (batch mode, or no
    shelf bar yet), so a caller never takes "could not check" for "all there"."""
    import maya.cmds as cmds
    if cmds.about(batch=True):
        return None
    try:
        names = shelves()
    except Exception:
        return None
    if not names:
        return None
    live = []                            # the normalised paths live shelf buttons source
    for shelf in names:
        for child in cmds.shelfLayout(shelf, query=True, childArray=True) or []:
            try:
                command = cmds.shelfButton(child, query=True, command=True) or ""
            except Exception:
                continue                 # separators and other non-buttons
            paths = _sourced(command)
            if paths:
                live.extend(_slashes(p) for p in paths if os.path.isfile(p.replace("\\\\", "\\")))
            else:                        # a command that is not a plain source (Python, eval): count it as written
                live.append(_slashes(command))
    return [label for label, script, _, _ in BUTTONS if not any(_slashes(script) in p for p in live)]


def _shelf_file(shelf):
    """Where Maya keeps this shelf: the folder of userShelfDir that holds its file (the optionVar shelfFile<n> of the
    shelf, else shelf_<name>), else the prefs/shelves folder addNewShelfTab saves new shelves to. Returns the path
    without .mel, as saveShelf takes it."""
    import maya.cmds as cmds
    stem = "shelf_" + shelf
    i = 1
    while cmds.optionVar(exists="shelfName%d" % i):
        if cmds.optionVar(query="shelfName%d" % i) == shelf and cmds.optionVar(exists="shelfFile%d" % i):
            stem = cmds.optionVar(query="shelfFile%d" % i) or stem
            break
        i += 1
    folders = [f.replace("\\", "/").rstrip("/") for f in cmds.internalVar(userShelfDir=True).split(";") if f]
    for f in folders:
        if os.path.isfile("%s/%s.mel" % (f, stem)):
            return "%s/%s" % (f, stem)
    prefs = [f for f in folders if f.lower().endswith("/prefs/shelves")]
    return "%s/%s" % ((prefs or folders)[0], stem)


def unavailable(mel_path=None):
    """Labels of BUTTONS whose script is not in this AdvancedSkeleton folder (an older version: no Control Panel
    before 6.9). These are never added; UPDATE_HINT says how to get them."""
    mel_path = mel_path or found()
    if not mel_path:
        return []
    folder = os.path.dirname(mel_path)
    return [label for label, script, _, _ in BUTTONS if not os.path.isfile(os.path.join(folder, *script.split("/")))]


def addable(mel_path=None):
    """missing_buttons() without the unavailable ones: what add_shelf_buttons would add. None when the shelves could
    not be read."""
    missing = missing_buttons()
    if missing is None:
        return None
    gone = set(unavailable(mel_path))
    return [m for m in missing if m not in gone]


def add_shelf_buttons(mel_path=None, shelf=None):
    """Add the BUTTONS no shelf has yet. shelf: None for the current shelf, or a shelf name; a new name makes that shelf
    (Maya's addNewShelfTab), only when there is something to put on it. Returns (shelf name, labels added)."""
    import maya.cmds as cmds
    import maya.mel as mel
    mel_path = (mel_path or found()).replace("\\", "/")
    if not mel_path:
        raise InstallError("AdvancedSkeleton was not found, so there is nothing for the buttons to run.")
    folder = os.path.dirname(mel_path) + "/"
    missing = addable(mel_path)
    if missing is None:
        raise InstallError("Maya's shelves could not be read, so no buttons were added.")
    if shelf:
        if not valid_shelf_name(shelf):
            raise InstallError("%r is not a shelf name Maya accepts: use letters, digits and underscores." % shelf)
        if not missing:
            return shelf, []
        if shelf not in shelves():
            if cmds.control(shelf, exists=True) or cmds.layout(shelf, exists=True):
                raise InstallError("Maya already has an interface element named %s. Pick another shelf name." % shelf)
            mel.eval('addNewShelfTab "%s"' % shelf)
        if shelf not in shelves():
            raise InstallError("Maya did not make the shelf %s." % shelf)
    else:
        shelf = current_shelf()
        if not shelf:
            raise InstallError("Maya has no current shelf. Pick a shelf of their own instead.")
        if not missing:
            return shelf, []
    added = []
    for label, script, run, icon in BUTTONS:
        if label not in missing:
            continue
        image = folder + icon
        if not os.path.isfile(image):
            image = "commandButton.png"
        cmds.shelfButton(parent=shelf, label=label, annotation=label, image=image, image1=image,
                         command='source "%s%s";%s' % (folder, script, run), sourceType="mel")
        added.append(label)
    try:                                 # show where they went, and write the shelf now so a crash does not lose them
        cmds.tabLayout(_shelf_top(), edit=True, selectTab=shelf)
        mel.eval('saveShelf "%s" "%s"' % (shelf, _shelf_file(shelf)))
    except Exception:
        pass
    return shelf, added
