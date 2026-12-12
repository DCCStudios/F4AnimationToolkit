#!/usr/bin/env python3
"""The two package forms of a release, listed or staged from the project (no archives are built here).

    python package_forms.py list  full|lite            the files and their total size
    python package_forms.py stage full|lite <folder>   copy the file set into an empty folder

Full ships the weapon textures (hax_fo4\\maya_fo4\\data\\weapons\\textures, about 1.3 GB) and works without a game
install. Lite leaves only that folder out: the catalogue, the thumbnails and everything else stay, and the weapon
browser, builder and Props read materials and textures from the user's game files (setting game_data_folder and
the other locations) or from textures the user fetched once (weapon browser, "Fetch all catalogue weapons").
The rig's own body, head, outfit, Pip-Boy and power armor textures (textures\\ beside the rig files, 60 files, about 58 MB
on rig 1.4.0, which the rig scenes reference) and the Selector page (as_selector\\) are part of both forms.

The release root is the folder that holds hax_fo4 and the rig files. Standard library only.
"""
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORMS = ("full", "lite")
RIG_FILES = ("FO4_Rig_Final.ma", "FO4_AdvancedSkeleton_Rig.ma", "FO4_AdvancedSkeleton_Rig.manifest.json", "FO4_Environment.ma",
             "FO4_PA_Rig_Final.ma", "FO4_PA_AdvancedSkeleton_Rig.ma", "FO4_PA_AdvancedSkeleton_Rig.manifest.json",
             "FO4_Rig_Fit.ma", "FO4_PA_Rig_Fit.ma", "FO4_BaseScene.ma", "FO4_PA_BaseScene.ma")
RIG_FOLDERS = ("textures", "as_selector")
WEAPON_TEXTURES = os.path.join("hax_fo4", "maya_fo4", "data", "weapons", "textures")
SKIP_DIRS = ("__pycache__", "tests", "research", "visual_qa", "build_tools")   # build_tools: packaging inputs of the build machine


def _walk(root, rel_folder):
    base = os.path.join(root, rel_folder)
    for d, dirs, files in os.walk(base):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
        for f in sorted(files):
            if f.endswith((".pyc", ".pyo")):
                continue
            yield os.path.relpath(os.path.join(d, f), root)


def list_files(form, root=None):
    """[(path relative to the release root, bytes)] of a form, "full" or "lite"."""
    if form not in FORMS:
        raise ValueError("form must be one of %s" % ", ".join(FORMS))
    root = root or ROOT
    out = []
    skip = os.path.normcase(WEAPON_TEXTURES) + os.sep
    data_build = os.path.normcase(os.path.join("hax_fo4", "maya_fo4", "data", "build_"))
    for rel in _walk(root, "hax_fo4"):
        if form == "lite" and os.path.normcase(rel).startswith(skip):
            continue
        if os.path.normcase(rel).startswith(data_build) and rel.endswith(".py"):
            continue                  # build scripts that regenerate package data from project files, not run time code
        out.append(rel)
    for f in RIG_FILES:
        if os.path.isfile(os.path.join(root, f)):
            out.append(f)
    for folder in RIG_FOLDERS:
        if os.path.isdir(os.path.join(root, folder)):
            out += list(_walk(root, folder))
    if os.path.isdir(os.path.join(root, "tools")):
        out += [os.path.join("tools", f) for f in runtime_tools(root)]
    out += [rel for rel in guide_docs(root) if rel not in out]
    return [(rel, os.path.getsize(os.path.join(root, rel))) for rel in out]


GUIDE_MANIFEST = os.path.join("hax_fo4", "f4_toolkit", "guide", "guides.json")


def guide_docs(root=None):
    """The guide window's documents outside hax_fo4 (paths from the release root) that its manifest
    (hax_fo4/f4_toolkit/guide/guides.json) lists and that exist, for example docs/rig/FO4_Rig_Guide.md. Both forms ship them;
    the installer copies them into the installed toolkit's docs folder."""
    import json
    root = root or ROOT
    try:
        with open(os.path.join(root, GUIDE_MANIFEST), "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    out = []
    for tab in data.get("tabs") or []:
        for rel in (tab.get("files") or []) if isinstance(tab, dict) else []:
            rel = os.path.normpath(str(rel))
            if not os.path.normcase(rel).startswith(os.path.normcase("hax_fo4") + os.sep) and \
                    os.path.isfile(os.path.join(root, rel)) and rel not in out:
                out.append(rel)
    return out


# What the toolkit and the rig scenes call: fo4_panel is what the buttons of the rig's Control Panel layout run (rig 1.4.0).
RIG_TOOL_ENTRIES = ("fo4_rig_tools", "fo4_selector", "fo4rig_root", "fo4_panel")


def runtime_tools(root=None):
    """The rig tools a release needs: the entry modules and every tools module they load (import, _sibling() or a
    "<name>.py" file path), plus README_rig_config.md. Build, check and test scripts (build_*, verify_*, *_check,
    test_*, measure_*) stay out: they name folders of the build machine and are not needed to animate."""
    import re
    folder = os.path.join(root or ROOT, "tools")
    have = set(f[:-3] for f in os.listdir(folder) if f.endswith(".py"))
    rx = re.compile(r"^\s*(?:import|from)\s+([A-Za-z_]\w*)|_sibling\(\s*[\"'](\w+)[\"']|spec_from_file_location\(\s*[\"'](\w+)[\"']"
                    r"|import_module\(\s*[\"'](\w+)[\"']", re.M)      # import_module: fo4_rig_tools loads fo4rig_as_mirror that way
    todo, seen = [m for m in RIG_TOOL_ENTRIES if m in have], set()
    while todo:
        m = todo.pop()
        if m in seen:
            continue
        seen.add(m)
        with open(os.path.join(folder, m + ".py"), encoding="utf-8", errors="replace") as fh:
            for groups in rx.findall(fh.read()):
                for name in groups:
                    if name and name in have and name not in seen:
                        todo.append(name)
    out = sorted(m + ".py" for m in seen)
    if os.path.isfile(os.path.join(folder, "README_rig_config.md")):
        out.append("README_rig_config.md")
    return out


def summary(form, root=None):
    """{"form", "files", "bytes", "weapon_texture_bytes"} of a form."""
    files = list_files(form, root)
    tex = sum(b for rel, b in files if os.path.normcase(rel).startswith(os.path.normcase(WEAPON_TEXTURES) + os.sep))
    return {"form": form, "files": len(files), "bytes": sum(b for _r, b in files), "weapon_texture_bytes": tex}


def stage(form, dest, root=None):
    """Copy a form's files into dest (which must be empty or new). Returns summary(form)."""
    root = root or ROOT
    if os.path.isdir(dest) and os.listdir(dest):
        raise ValueError("%s is not empty" % dest)
    if os.path.normcase(os.path.abspath(dest)).startswith(os.path.normcase(os.path.abspath(root)) + os.sep + "hax_fo4"):
        raise ValueError("the destination must not be inside hax_fo4")
    for rel, _b in list_files(form, root):
        dst = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(root, rel), dst)
    return summary(form, root)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2 or argv[0] not in ("list", "stage") or argv[1] not in FORMS:
        print(__doc__)
        return 2
    if argv[0] == "list":
        for rel, b in list_files(argv[1]):
            print("%12d  %s" % (b, rel))
        s = summary(argv[1])
    else:
        if len(argv) < 3:
            print("stage needs a destination folder")
            return 2
        s = stage(argv[1], argv[2])
    print("%s form: %d files, %.1f MB (weapon textures %.1f MB)" % (s["form"], s["files"], s["bytes"] / 1048576.0,
                                                                   s["weapon_texture_bytes"] / 1048576.0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
