"""Download and set up AdvancedSkeleton when the computer has none.

    from maya_fo4 import as_install
    as_install.found()          # AdvancedSkeleton.mel the toolkit would use, or ""
    as_install.install()        # download the tested version, unpack it, remember it; returns AdvancedSkeleton.mel
    as_install.add_shelf_button()   # the same shelf button AdvancedSkeleton's own install.mel makes

The rig plays, imports and exports without AdvancedSkeleton. Its own tools need it: the picker and Selector, the
Control Panel, Mirror, and the MoCap Matcher the mocap retarget runs.

AdvancedSkeleton is not part of this toolkit and is not shipped with it. It is downloaded from its makers' site
(animationstudios.com.au) only when the user says yes. Its licence (eula.txt in the download): free for personal,
educational and non-commercial use; commercial use needs a licence from its makers.

The version is fixed to the one the rigs were built and tested with. The download is checked against that file's
SHA-256, so a changed or damaged file is refused instead of installed. It is unpacked into the toolkit's data folder
(<Documents>\\maya\\fo4_toolkit\\AdvancedSkeleton_v<version>), outside Maya's own folders, and the location
"advanced_skeleton_mel" is set to it. An AdvancedSkeleton the user already has is found first and never replaced.

Standard library only. Maya is needed only for the shelf button.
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
    return ("AdvancedSkeleton was not found on this computer.\n\n"
            "The rig plays, imports and exports without it. Its own tools need it: the picker and Selector, the Control "
            "Panel, Mirror, and the MoCap Matcher that the mocap retarget uses.\n\n"
            "Download AdvancedSkeleton %s (%d MB) from animationstudios.com.au and set it up now?\n\n%s"
            % (VERSION, round(SIZE / 1e6), LICENCE))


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


def add_shelf_button(mel_path=None):
    """The shelf button AdvancedSkeleton's own install.mel makes (source the script, open its window), on the current
    shelf, unless a shelf already has a button that sources that file. Returns the button, or None."""
    import maya.cmds as cmds
    import maya.mel as mel
    mel_path = (mel_path or found()).replace("\\", "/")
    if not mel_path:
        return None
    top = mel.eval("$f4as = $gShelfTopLevel")
    for shelf in cmds.tabLayout(top, query=True, childArray=True) or []:
        for child in cmds.shelfLayout(shelf, query=True, childArray=True) or []:
            try:
                if "AdvancedSkeleton.mel" in (cmds.shelfButton(child, query=True, command=True) or ""):
                    return None
            except Exception:
                continue
    icon = os.path.dirname(mel_path) + "/AdvancedSkeletonFiles/icons/AS.png"
    return cmds.shelfButton(parent=cmds.tabLayout(top, query=True, selectTab=True), label="AdvancedSkeleton",
                            annotation="AdvancedSkeleton", image=icon if os.path.isfile(icon) else "commandButton.png",
                            image1=icon if os.path.isfile(icon) else "commandButton.png",
                            command='source "%s";AdvancedSkeleton;' % mel_path, sourceType="mel", style="iconOnly")
