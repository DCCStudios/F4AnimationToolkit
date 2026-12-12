"""The toolkit's scriptJobs, one per name, in a registry that survives the toolkit's Reload. Maya only.

Reload forgets every maya_fo4 module, so a guard in a module's globals would register the job again each time (audit A11,
defect 3: 1, 2, 3, 4 SceneOpened jobs). The ids live on __main__ for the Maya session instead (never in an optionVar:
an id saved there would name another job in the next session). Registering a name kills the job it had; closing the
toolkit kills them all.

Each entry keeps the line Maya's `scriptJob -listJobs` gave for the job when it was made. A job is killed only when Maya
still lists that same line for that id, so an id that is not ours (a hand edited store, a user's job) is never killed
(audit A12, N7).

    register(name, event, fn)   kill the job registered under name, then make the new one; returns its id (None in batch)
    kill(name), kill_all()      kill one job or every job of the registry (only jobs verified as ours)
    registered()                {name: id} of the jobs that still exist and are ours
    flag(name[, value])         a small session value beside the jobs; flag(name) reads it, flag(name, None) clears it
    register_job(name, **scriptJob flags), kill_prefix(prefix)
                                any scriptJob (attributeChange, killWithScene) under a name; kill a family of them
    register_callback(name, add), remove_callback(name)
                                OpenMaya scene message callbacks under a name; kill_all removes them too
"""
import __main__

import maya.cmds as cmds

STORE = "_fo4_toolkit_session"
_UNSET = object()


def _store():
    data = getattr(__main__, STORE, None)
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), dict) or not isinstance(data.get("flags"), dict):
        data = {"jobs": {}, "flags": {}}
        setattr(__main__, STORE, data)
    return data


def _listed(job):
    """The line `scriptJob -listJobs` gives for a job id, or None when Maya lists no such job."""
    try:
        for line in cmds.scriptJob(listJobs=True) or []:
            head = line.split(":", 1)[0].strip()
            if head == str(job):
                return line.strip()
    except Exception:
        return None
    return None


def _ours(entry):
    """The job id of a registry entry when Maya still lists it exactly as it did when the toolkit made it, else None."""
    if not isinstance(entry, dict) or not isinstance(entry.get("id"), int) or isinstance(entry.get("id"), bool):
        return None
    line = _listed(entry["id"])
    return entry["id"] if line is not None and line == entry.get("line") else None


def register(name, event, fn):
    if cmds.about(batch=True):
        return None
    kill(name)
    job = cmds.scriptJob(event=[event, fn], protected=False)
    _store()["jobs"][name] = {"id": job, "event": event, "line": _listed(job)}
    return job


def register_job(name, **kwargs):
    """Like register, for any kind of scriptJob: kwargs go to cmds.scriptJob (for example attributeChange=[plug, fn],
    killWithScene=True). Returns the job id (None in batch)."""
    if cmds.about(batch=True):
        return None
    kill(name)
    job = cmds.scriptJob(protected=False, **kwargs)
    _store()["jobs"][name] = {"id": job, "event": next(iter(kwargs), ""), "line": _listed(job)}
    return job


def kill_prefix(prefix):
    """Kill every job of the registry whose name starts with prefix (only jobs verified as ours)."""
    for name in [n for n in list(_store()["jobs"]) if n.startswith(prefix)]:
        kill(name)


def kill(name):
    entry = _store()["jobs"].pop(name, None)
    job = _ours(entry)
    if job is not None:
        cmds.scriptJob(kill=job, force=True)
    return job


def kill_all():
    for name in list(_store()["jobs"]):
        kill(name)
    for name in list(_callbacks()):
        remove_callback(name)


# OpenMaya scene message callbacks (reference created, loaded, unloaded, removed: events scriptJob has no names for), one
# per name, kept beside the jobs so a Reload or the toolkit's close removes them. Their ids are opaque objects that only
# MMessage.removeCallback understands, so they need no ownership check: nobody else can put one in this store by hand.

def _callbacks():
    data = _store()
    if not isinstance(data.get("callbacks"), dict):
        data["callbacks"] = {}
    return data["callbacks"]


def register_callback(name, add):
    """add() makes the callback(s) and returns an id or a list of ids; the old callbacks under name are removed first.
    Returns the ids (None in batch)."""
    if cmds.about(batch=True):
        return None
    remove_callback(name)
    ids = add()
    ids = list(ids) if isinstance(ids, (list, tuple)) else [ids]
    _callbacks()[name] = ids
    return ids


def remove_callback(name):
    ids = _callbacks().pop(name, None) or []
    try:
        import maya.api.OpenMaya as om
    except Exception:
        return 0
    n = 0
    for cb in ids:
        try:
            om.MMessage.removeCallback(cb)
            n += 1
        except Exception:
            pass
    return n


def registered():
    out = {}
    for n, entry in _store()["jobs"].items():
        job = _ours(entry)
        if job is not None:
            out[n] = job
    return out


def flag(name, value=_UNSET):
    flags = _store()["flags"]
    if value is _UNSET:
        return flags.get(name)
    if value is None:
        flags.pop(name, None)
        return None
    flags[name] = value
    return value
