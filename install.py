"""One-step installer of the F4 Animation Toolkit for Maya. Run by install.bat and uninstall.bat.

    install.bat                     install into Maya 2025's user scripts folder
    install.bat --scripts <folder>  install into another Maya scripts folder
    uninstall.bat                   remove what the install put there (your scenes and settings stay)

It finds Maya's user folder (the MAYA_APP_DIR environment variable when set, else <Documents>\\maya), then runs the
toolkit's own installer, hax_fo4\\install_fo4_tools.py, with this folder as the rig folder. That installer backs up
every file it replaces, installs everything or nothing, and can be run again to update, also while Maya is open.

Needs no Python of your own: install.bat uses the Python that ships with Maya (mayapy). Standard library only.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MAYA_VERSION = "2025"


def documents_folder():
    """The user's Documents folder, also when Windows has moved it (OneDrive, another drive)."""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]
            # FOLDERID_Documents {FDD39AD0-238F-46AF-ADB4-6C85480369C7}
            fid = GUID(0xFDD39AD0, 0x238F, 0x46AF, (ctypes.c_ubyte * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7))
            out = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(fid), 0, None, ctypes.byref(out)) == 0 and out.value:
                path = out.value
                ctypes.windll.ole32.CoTaskMemFree(out)
                return path
        except Exception:
            pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def maya_user_folder():
    env = os.environ.get("MAYA_APP_DIR", "").strip()
    return env if env else os.path.join(documents_folder(), "maya")


def scripts_folder(version=MAYA_VERSION):
    return os.path.join(maya_user_folder(), version, "scripts")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Install or remove the F4 Animation Toolkit for Maya.")
    ap.add_argument("action", nargs="?", default="install", choices=("install", "uninstall", "status"))
    ap.add_argument("--scripts", default="", help="the Maya scripts folder to install into (default: Maya %s's own)" % MAYA_VERSION)
    ap.add_argument("--maya-version", default=MAYA_VERSION, help="the Maya version folder under the Maya user folder (default %s)"
                                                                 % MAYA_VERSION)
    args, rest = ap.parse_known_args(argv)
    hax = os.path.join(HERE, "hax_fo4")
    if not os.path.isfile(os.path.join(hax, "install_fo4_tools.py")):
        print("hax_fo4\\install_fo4_tools.py is not beside this file. Download or clone the whole repository and run install.bat "
              "from its folder.")
        return 2
    scripts = os.path.abspath(args.scripts) if args.scripts else scripts_folder(args.maya_version)
    print("F4 Animation Toolkit")
    print("  toolkit and rig folder: %s" % HERE)
    print("  Maya scripts folder:    %s" % scripts)
    if args.action == "install":
        os.makedirs(scripts, exist_ok=True)
    elif not os.path.isdir(scripts):
        print("That scripts folder does not exist, so there is nothing to %s." % ("remove" if args.action == "uninstall" else "report"))
        return 0 if args.action == "uninstall" else 2
    sys.path.insert(0, hax)
    import install_fo4_tools
    code = install_fo4_tools.main([args.action, "--scripts", scripts] + rest)
    try:
        if args.action == "install" and code == 0 and "--no-shelf" not in rest:
            install_fo4_tools.write_own_shelf(scripts)          # a Maya that has no shelf files yet
        elif args.action == "uninstall" and code == 0:
            install_fo4_tools.remove_own_shelf(scripts)
    except Exception as e:
        print("  shelf: %s" % e)
    print("")
    if args.action == "install" and code == 0:
        print("Installed. Next:")
        print("  1. Start Maya %s (restart it if it was open)." % args.maya_version)
        print("  2. Press the F4Toolkit button (on the Custom shelf, or on a shelf named F4Toolkit in a new Maya).")
        print("     If it is not there, run this in the Script Editor (Python):")
        print("         import f4_toolkit_launcher; f4_toolkit_launcher.launch()")
        print("  3. In the toolkit: Scene setup, \"New animation scene\". The Guide button explains every tool.")
        print("Keep this folder where it is: the rig scenes are read from here. If you move it, run install.bat again.")
    elif args.action == "install":
        print("The install did not finish (exit code %s). Nothing was left half done; the lines above say why." % code)
    elif args.action == "uninstall" and code == 0:
        print("Removed. Your scenes, your toolkit settings and this folder were not touched.")
    elif args.action == "uninstall":
        print("The uninstall did not finish (exit code %s). Every change was undone; the lines above say why." % code)
    return code


if __name__ == "__main__":
    sys.exit(main())
