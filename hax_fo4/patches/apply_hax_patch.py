#!/usr/bin/env python3
"""Apply or revert the Fallout 4 per-clip hook in HaxGameExporter.py and HaxExporterSettings.py.

    python apply_hax_patch.py status  <scripts folder>
    python apply_hax_patch.py apply   <scripts folder>
    python apply_hax_patch.py revert  <scripts folder>
    python apply_hax_patch.py diff    <scripts folder with unpatched files> <out.diff>

<scripts folder> is the folder that holds HaxGameExporter.py and hax_exporter_data.

The patch is a fixed list of text edits, each anchored on lines that must occur exactly
once. Apply is idempotent: a file that already carries every edit is left alone, and a file
patched by an earlier version is brought up to date. Both files are checked first (anchors,
edited patched regions, read-only flags); if either cannot be changed, neither is. The new
texts are written to temporary files, both files are backed up and then both are replaced;
an error on the way puts back the file already replaced. Each changed file keeps a backup
beside it, named <file>.bak_pre_fo4hook_<timestamp> on apply and
<file>.bak_fo4hook_revert_<timestamp> on revert. Line endings are kept as found.

The patch also carries one fix to the exporter itself, approved by its owner: the settings
node is created with skipSelect, so an export in a scene without that node keeps its joints.

hax_exporter_fo4_hook.diff in this folder is the same patch as a unified diff, for reading.
Standard library only. Runs under any Python 3, Maya is not needed.
"""
import datetime
import difflib
import os
import shutil
import sys

MARK = "FO4 HOOK"

# Each edit: (anchor text, replacement text). The anchor must be unique in the unpatched
# file and the replacement must be unique in the patched file. Text uses \n; the file's
# own line ending is restored on write.

SETTINGS_EDITS = [
    (
        '''def register_export_process(process_id, display_name, widget_class, process_func):
''',
        '''def register_export_process(process_id, display_name, widget_class, process_func,
                            clip_func=None, blocks_scene_bake=False):  # FO4 HOOK: two optional arguments
''',
    ),
    (
        '''        "widget_class": widget_class,
        "process_func": process_func
    }
''',
        '''        "widget_class": widget_class,
        "process_func": process_func,
        "clip_func": clip_func,  # FO4 HOOK: optional per-clip step, called inside the export loop
        "blocks_scene_bake": blocks_scene_bake  # FO4 HOOK: process forbids Bake from Constraints
    }
''',
    ),
    (
        '''def is_verbose_logging_enabled():
    """Check if verbose logging is enabled"""
    return get_verbose_logging()
''',
        '''def is_verbose_logging_enabled():
    """Check if verbose logging is enabled"""
    return get_verbose_logging()


# >>> FO4 HOOK BEGIN (hax_fo4): per-clip export process step
def process_declares_clip_step(process_id):
    """
    True if an ExportProcess_*.py file declares a per-clip step for this process id.

    A process file opts in with a top-level line: HAX_PROCESS_CLIP_STEP = "<process id>"
    The files are only read as text here, so a process without the line is never
    loaded during the export loop and behaves exactly as before.
    """
    import re
    process_folder = os.path.dirname(os.path.abspath(__file__))
    pattern = re.compile(r'^HAX_PROCESS_CLIP_STEP\\s*=\\s*["\\']([^"\\']+)["\\']', re.MULTILINE)
    for script_path in glob.glob(os.path.join(process_folder, "ExportProcess_*.py")):
        try:
            with open(script_path, "r") as f:
                text = f.read()
        except Exception:
            continue
        if process_id in pattern.findall(text):
            return True
    return False


def _clip_step_process_info():
    """Registry entry of the active process, loading the process files once per module instance."""
    process_id = get_export_process()
    if process_id == "default":
        return None
    if not _registered_processes:
        discover_and_load_processes()
    return _registered_processes.get(process_id)


def process_clip_in_scene(context):
    """
    Per-clip step of the active export process. The exporter calls it once per clip,
    right after the FBX is written and while the export setup (layers, time unit,
    temporary duplicates) is still live.

    Returns: True if there was nothing to do or the step succeeded, False on error
    """
    process_info = _clip_step_process_info()
    clip_func = process_info.get("clip_func") if process_info else None
    if not clip_func:
        return True
    try:
        return clip_func(context)
    except Exception as e:
        import traceback
        log_message("Error in per-clip export step: %s" % str(e))
        log_message(traceback.format_exc())
        return False


def process_blocks_scene_bake():
    """True if the active export process forbids baking the scene's own joints."""
    process_info = _clip_step_process_info()
    return bool(process_info and process_info.get("blocks_scene_bake"))
# <<< FO4 HOOK END
''',
    ),
    (
        '''    if not cmds.objExists(SETTINGS_NODE):
        cmds.createNode("script", name=SETTINGS_NODE)
    return SETTINGS_NODE
''',
        '''    if not cmds.objExists(SETTINGS_NODE):
        # FO4 HOOK: skipSelect keeps the selection. Without it, an export in a scene that had no
        # settings node created the node mid-export, lost the joint selection and wrote 0 joints.
        cmds.createNode("script", name=SETTINGS_NODE, skipSelect=True)
    return SETTINGS_NODE
''',
    ),
]

EXPORTER_EDITS = [
    (
        '''        log_message("\\n-- Starting export of %d clips --" % len(clips_to_export))
        session_root = root
''',
        '''        log_message("\\n-- Starting export of %d clips --" % len(clips_to_export))
        session_root = root
        export_process_clip_module = load_export_process_clip_module()  # FO4 HOOK
''',
    ),
    (
        '''                if export_settings.get("bakeFromConstraints", False):
                    log_message("Bake from Constraints enabled - baking animation on joints")
''',
        '''                if export_settings.get("bakeFromConstraints", False) and not export_process_blocks_scene_bake(export_process_clip_module):  # FO4 HOOK
                    log_message("Bake from Constraints enabled - baking animation on joints")
''',
    ),
    (
        '''                    exported_fbx_paths.append(out_path)  # Track for Skyrim conversion
''',
        '''                    exported_fbx_paths.append(out_path)  # Track for Skyrim conversion
                    # FO4 HOOK: let the export process read the scene while the clip setup is live
                    run_export_process_clip_step(export_process_clip_module, {
                        "clip": dict(clip),
                        "fbx_path": out_path,
                        "root": root,
                        "export_joints": list(export_joints),
                        "start": adjusted_start,
                        "end": adjusted_end,
                        "fps": clip_fps,
                        "scene_fps": orig_fps,
                        "is_sequence": sequence_segments is not None,
                        "namespace": namespace,
                        "original_root": original_root,
                        "original_export_joints": list(joints_for_export),
                        "sequence_segments": [list(seg) for seg in sequence_segments] if sequence_segments is not None else None,
                        "continuous_root": clip.get(SEQUENCE_ROOT_KEY, True),
                        "remove_namespaces": bool(export_settings.get("removeNamespaces", False)),
                        "move_to_origin": bool(export_settings.get("moveToOrigin", False)),
                        "rotation_offset": bool((export_settings.get("rotationOffset") or {}).get("enabled", False)),
                    })
''',
    ),
    (
        '''# Namespace dropdown and filtering logic
NAMESPACE_MENU = "namespaceDropdown"
''',
        '''# >>> FO4 HOOK BEGIN (hax_fo4): per-clip export process step
def load_export_process_clip_module():
    """
    Load HaxExporterSettings once for an export session, but only when the active
    export process declares a per-clip step. Returns the module, or None.

    None is the result for the Default process, for the Skyrim process and for an
    older HaxExporterSettings.py, so those exports run exactly as before.
    """
    try:
        if sys.version_info[0] < 3:
            return None
        # No settings node means the Default process. Looking further would create the
        # node, and creating a node changes the selection the export is about to use.
        if not cmds.objExists("haxExportProcessSettings"):
            return None
        script_path = find_export_process_script()
        if not script_path:
            return None
        import importlib.util
        spec = importlib.util.spec_from_file_location("HaxExporterSettings", script_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if not hasattr(module, "process_declares_clip_step"):
            return None
        process_id = module.get_export_process()
        if process_id == "default" or not module.process_declares_clip_step(process_id):
            return None
        log_message("Export process '%s' has a per-clip step" % process_id)
        return module
    except Exception as e:
        log_message('Error loading the per-clip export step: %s\\n%s' % (str(e), traceback.format_exc()))
        return None


def run_export_process_clip_step(module, context):
    """Run the active process's per-clip step. Does nothing when module is None."""
    if module is None:
        return True
    try:
        result = module.process_clip_in_scene(context)
        if not result:
            log_message("WARNING: per-clip export step failed for %s" % context.get("fbx_path", ""))
        return result
    except Exception as e:
        log_message('Error in per-clip export step: %s\\n%s' % (str(e), traceback.format_exc()))
        return False


def export_process_blocks_scene_bake(module):
    """True if the active process forbids Bake from Constraints. Says so in the log and as a warning."""
    if module is None:
        return False
    try:
        if module.process_blocks_scene_bake():
            message = ("Bake from Constraints is ignored: the active export process samples the joints "
                       "directly, and baking would destroy the constraints between the rig and the game skeleton.")
            log_message(message)
            cmds.warning(message)
            return True
    except Exception as e:
        log_message('Error checking the export process bake rule: %s' % str(e))
    return False
# <<< FO4 HOOK END

# Namespace dropdown and filtering logic
NAMESPACE_MENU = "namespaceDropdown"
''',
    ),
]

FILES = [
    ("HaxGameExporter.py", EXPORTER_EDITS),
    (os.path.join("hax_exporter_data", "Process", "HaxExporterSettings.py"), SETTINGS_EDITS),
]

# Edits that a file patched by an earlier version of this patch lacks. A file that carries every
# other edit and none of these is "patched by an older version": apply adds them, revert leaves
# their anchors alone (they were never changed).
LATER_EDITS = {
    "hax_exporter_data/Process/HaxExporterSettings.py": [3],   # the skipSelect fix for the 0 joint FBX
}

# Text an earlier version of this patch wrote, and what it becomes now. A file patched by
# that version is upgraded on apply and reverted cleanly.
_OLD_CLIP_STEP_TAIL = '''                        "is_sequence": sequence_segments is not None,
                        "namespace": namespace,
                    })
'''
_NEW_CLIP_STEP_TAIL = EXPORTER_EDITS[2][1][EXPORTER_EDITS[2][1].index('                        "is_sequence"'):]
UPGRADES = {
    "HaxGameExporter.py": [(EXPORTER_EDITS[2][1].replace(_NEW_CLIP_STEP_TAIL, _OLD_CLIP_STEP_TAIL), EXPORTER_EDITS[2][1])],
}

PATCHED = "patched"
UNPATCHED = "unpatched"
OLDER = "patched by an older version (apply upgrades it)"


class PatchError(RuntimeError):
    """The patch cannot be applied or reverted; nothing was changed."""


def _key(rel):
    return rel.replace("\\", "/")


def _upgraded(rel, text):
    """(text with older patch versions brought up to date, number of upgrades made)."""
    n = 0
    for old, new in UPGRADES.get(_key(rel), []):
        if text.count(old) == 1 and text.count(new) == 0:
            text = text.replace(old, new)
            n += 1
    return text, n


def _read(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    text = raw.decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    return text.replace("\r\n", "\n"), newline


def _edit_states(text, edits):
    """Per edit: "applied" (its new text occurs once), "unapplied" (no new text, anchor once) or "bad"."""
    out = []
    for old, new in edits:
        n_new, n_old = text.count(new), text.count(old)
        if n_new == 1:
            out.append("applied")
        elif n_new == 0 and n_old == 1:
            out.append("unapplied")
        else:
            out.append("bad")
    return out


def _state(text, edits, rel=""):
    """PATCHED, UNPATCHED, OLDER or a description of why the file is neither."""
    states = _edit_states(text, edits)
    later = set(LATER_EDITS.get(_key(rel), []))
    if all(s == "applied" for s in states):
        return PATCHED
    if all(s == "unapplied" for s in states):
        return UNPATCHED
    if later and all(states[i] == ("unapplied" if i in later else "applied") for i in range(len(states))):
        return OLDER
    for i, ((old, new), st) in enumerate(zip(edits, states)):
        if st == "bad":
            return "edit %d: its anchor occurs %d times and its patched text %d times (expected one of them once), first line: %s" % (
                i + 1, text.count(old), text.count(new), old.strip().splitlines()[0])
    return "partly patched: %d of %d edits present (the patched region was edited by hand)" % (
        sum(1 for s in states if s == "applied"), len(edits))


def patched_text(text, edits):
    for old, new in edits:
        if text.count(new) == 0:
            text = text.replace(old, new)
    return text


def reverted_text(text, edits):
    for old, new in edits:
        text = text.replace(new, old)
    return text


def can_apply(state):
    return state in (PATCHED, UNPATCHED, OLDER)


def status(scripts_dir, out=print):
    result = {}
    for rel, edits in FILES:
        path = os.path.join(scripts_dir, rel)
        if not os.path.exists(path):
            result[rel] = "missing"
        else:
            text, nup = _upgraded(rel, _read(path)[0])
            result[rel] = _state(text, edits, rel)
            if nup and result[rel] == PATCHED:
                result[rel] = OLDER
        out("%-55s %s" % (rel, result[rel]))
    return result


def _stamp():
    return datetime.datetime.now().strftime("%Y%m%d_%H%M%S")


def file_is_writable(path):
    """False for a read-only file (the attribute or the permissions)."""
    if not os.path.exists(path):
        return os.access(os.path.dirname(path) or ".", os.W_OK)
    if not os.access(path, os.W_OK):
        return False
    try:
        import stat
        return not (os.stat(path).st_mode & stat.S_IWRITE) == 0
    except OSError:
        return False


def prepare(scripts_dir, action):
    """Check both files and work out the new texts. Raises PatchError when the action cannot run.

    Returns a list of (rel, path, new_text or None, newline, message): None means the file stays."""
    if action not in ("apply", "revert"):
        raise ValueError(action)
    plans = []
    problems = []
    for rel, edits in FILES:
        path = os.path.join(scripts_dir, rel)
        if not os.path.exists(path):
            problems.append("%s not found" % path)
            continue
        try:
            text, newline = _read(path)
        except OSError as e:
            # A file another program holds open without sharing (an editor, a sync tool): a refusal, not a crash.
            problems.append("%s cannot be read (%s); close the program that holds it and run again" % (path, e.strerror or e))
            continue
        except UnicodeDecodeError as e:
            problems.append("%s is not UTF-8 text (%s)" % (path, e))
            continue
        text, nup = _upgraded(rel, text)
        state = _state(text, edits, rel)
        if nup and state == PATCHED:
            state = OLDER
        if not can_apply(state):
            problems.append("%s cannot be %s (%s)" % (rel, "patched" if action == "apply" else "reverted", state))
            continue
        if action == "apply":
            if state == PATCHED:
                plans.append((rel, path, None, newline, "%s already patched" % rel))
                continue
            new = patched_text(text, edits)
            msg = "%s %s" % (rel, "upgraded from an older version of the patch" if state == OLDER else "patched")
        else:
            if state == UNPATCHED:
                plans.append((rel, path, None, newline, "%s is not patched" % rel))
                continue
            new = reverted_text(text, edits)
            msg = "%s reverted" % rel
        if not file_is_writable(path):
            problems.append("%s is read-only; clear the read-only flag or close the program that holds it" % path)
            continue
        plans.append((rel, path, new, newline, msg))
    if problems:
        raise PatchError("; ".join(problems))
    return plans


def _replace(tmp, path):
    os.replace(tmp, path)


def commit(plans, kind, out=print, created=None, intent=None):
    """Write the planned texts: stage both to temporary files, back up, replace both. On any error
    the files already replaced get their backup back and every temporary file is removed, so
    either both files change or neither does. Returns the backup paths (also added to created).

    intent, when given, is told each step before it happens, so a caller with an on-disk journal can
    undo it after a hard kill: intent("created", path) before a temporary or backup file is written,
    intent("replaced", path, backup) before path is replaced (backup holds the old bytes by then)."""
    intent = intent or (lambda *a: None)
    stamp = _stamp()
    suffix = ".bak_pre_fo4hook_" if kind == "apply" else ".bak_fo4hook_revert_"
    work = [p for p in plans if p[2] is not None]
    for rel, _path, new, _nl, msg in plans:
        if new is None:
            out(msg)
    staged, backups, replaced = [], [], []
    try:
        for rel, path, new, newline, _msg in work:
            tmp = path + ".fo4tmp"
            intent("created", tmp)
            staged.append(tmp)
            with open(tmp, "wb") as fh:
                fh.write(new.replace("\n", newline).encode("utf-8"))
        for rel, path, _new, _nl, _msg in work:
            backup = "%s%s%s" % (path, suffix, stamp)
            n = 2
            while os.path.exists(backup):        # a run in the same second must not overwrite an earlier backup
                backup = "%s%s%s_%d" % (path, suffix, stamp, n)
                n += 1
            intent("created", backup)
            backups.append(backup)
            shutil.copy2(path, backup)
        for (rel, path, _new, _nl, msg), tmp, backup in zip(work, staged, backups):
            intent("replaced", path, backup)
            _replace(tmp, path)
            replaced.append((path, backup))
            out("%s, backup %s" % (msg, os.path.basename(backup)))
    except Exception as e:
        failed = []
        for path, backup in reversed(replaced):
            try:
                shutil.copy2(backup, path)
            except Exception as e2:
                failed.append("%s (%s)" % (path, e2))
        for f in staged + ([] if failed else backups):
            try:
                if os.path.exists(f):
                    os.remove(f)
            except OSError:
                pass
        if failed:
            raise PatchError("writing failed (%s) and these files could not be put back: %s. Their backups are beside them."
                             % (e, ", ".join(failed)))
        raise PatchError("writing failed (%s); both files are as they were" % e)
    if created is not None:
        created.extend(backups)
    return backups


def restore(backups_by_path):
    """Put files back from backups made by commit ({path: backup}). Used by the installer's roll back."""
    for path, backup in backups_by_path.items():
        shutil.copy2(backup, path)


def apply(scripts_dir, out=print, created=None):
    """Apply the patch to both files, or to neither. Returns True when both end up patched."""
    try:
        commit(prepare(scripts_dir, "apply"), "apply", out, created)
        return True
    except PatchError as e:
        out("ERROR %s; nothing changed" % e if "as they were" not in str(e) else "ERROR %s" % e)
        return False


def revert(scripts_dir, out=print, created=None):
    """Remove the patch from both files, or from neither. Returns True when both end up unpatched."""
    try:
        commit(prepare(scripts_dir, "revert"), "revert", out, created)
        return True
    except PatchError as e:
        out("ERROR %s; nothing changed" % e if "as they were" not in str(e) else "ERROR %s" % e)
        return False


def make_diff(scripts_dir, out_path):
    """Write the unified diff of the patch against the unpatched files in scripts_dir."""
    chunks = []
    for rel, edits in FILES:
        text, _newline = _read(os.path.join(scripts_dir, rel))
        if _state(text, edits, rel) != UNPATCHED:
            raise SystemExit("%s is not an unpatched file" % rel)
        a = text.splitlines(keepends=True)
        b = patched_text(text, edits).splitlines(keepends=True)
        name = rel.replace("\\", "/")
        chunks.extend(difflib.unified_diff(a, b, "a/" + name, "b/" + name, n=3))
    with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.writelines(chunks)
    return len(chunks)


def main(argv):
    """Exit codes: 0 done, 1 refused or failed (nothing changed), 2 usage."""
    # A path the console code page cannot hold must not crash the print of it (same rule as install_fo4_tools.main).
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="backslashreplace")
        except Exception:
            pass
    if len(argv) < 3 or argv[1] not in ("status", "apply", "revert", "diff"):
        print(__doc__)
        return 2
    if argv[1] == "status":
        states = status(argv[2])
        return 0 if all(can_apply(s) for s in states.values()) else 1
    if argv[1] == "apply":
        return 0 if apply(argv[2]) else 1
    if argv[1] == "revert":
        return 0 if revert(argv[2]) else 1
    if len(argv) < 4:
        print(__doc__)
        return 2
    print("%d diff lines written to %s" % (make_diff(argv[2], argv[3]), argv[3]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
