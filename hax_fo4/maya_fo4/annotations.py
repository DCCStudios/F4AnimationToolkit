"""Timeline bookmarks to HKX annotations and back.

A Fallout 4 annotation is an event string at a time in seconds on track 0 of the clip.
In Maya the animator authors them as timeSliderBookmark nodes, the same way the Skyrim
process of the exporter works: the bookmark's name is the event text and its start frame
is the event time. A bookmark belongs to every clip whose frame range contains it.

The event vocabulary for auto complete lives in data/annotation_vocabulary.json and is
meant to be edited.
"""
import json
import math
import os

import maya.cmds as cmds
import maya.mel as mel

VOCABULARY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "annotation_vocabulary.json")
BOOKMARK_COLOR = (0.35, 0.75, 0.35)
TRACK_ATTR = "fo4AnnotationTrack"      # long attribute on a bookmark node: the HKX annotation track. Absent means track 0.
SOURCE_TIME_ATTR = "fo4AnnotationSourceTime"   # double on a bookmark node: the event's exact time in seconds in the
                                               # source clip (it lay past the end, or between frames)
EMPTY_ATTR = "fo4AnnotationImportedEmpty"      # bool on a bookmark node: the importer kept an event whose text is empty
RIG_ATTR = "fo4AnnotationRig"          # string on a bookmark node: the namespace of the rig whose clip the importer made the
                                       # event for ("" is the rig without a namespace). Absent: the event belongs to every rig
                                       # (made by hand), and every rig's export writes it.
SOURCE_TEXT_ATTR = "fo4AnnotationSourceText"   # string on a bookmark node: the source text of an event the importer kept as it
                                               # was although the rules reject it (spaces in it, as 8 vanilla strings have)
PLUGINS_OPTION = "fo4AnnotationPlugins"        # optionVar (string, paths joined by ";"): plugins whose ANIO and SNDR
                                               # editor IDs the validator accepts. FO4_ANNOTATION_PLUGINS does the same.


def _scene_fps():
    try:
        fps = float(mel.eval("currentTimeUnitToFPS"))
        return fps if fps > 0 else 30.0
    except Exception:
        return 30.0


def _ensure_plugin():
    try:
        if not cmds.pluginInfo("timeSliderBookmark", query=True, loaded=True):
            cmds.loadPlugin("timeSliderBookmark", quiet=True)
        return True
    except Exception:
        return False


def read_bookmarks():
    """All timeline bookmarks as [{"frame": float, "text": str, "node": str}], sorted by frame.

    Reads the timeSliderBookmark nodes directly (attributes name and timeRangeStart), so it
    also works in mayapy, where the bookmark manager module cannot be used.
    """
    _ensure_plugin()
    out = []
    try:
        nodes = cmds.ls(type="timeSliderBookmark") or []
    except Exception:
        nodes = []
    for order, node in enumerate(nodes):
        try:
            frame = float(cmds.getAttr(node + ".timeRangeStart"))
            text = cmds.getAttr(node + ".name")
            text = "" if text is None else text
        except Exception:
            continue
        track, source, kept = read_bookmark_marks(node, text)
        out.append({"frame": frame, "text": str(text), "node": node, "track": track, "source_seconds": source, "order": order,
                    "kept": kept, "imported_empty": kept})
    out.sort(key=lambda b: (b["frame"], b["order"]))
    return out


def bookmark_rig(node):
    """The namespace of the rig a bookmark belongs to (RIG_ATTR), or None for a bookmark every rig shares."""
    try:
        if cmds.attributeQuery(RIG_ATTR, node=node, exists=True):
            return (cmds.getAttr("%s.%s" % (node, RIG_ATTR)) or "").strip(":")
    except Exception:
        pass
    return None


def set_bookmark_rig(node, namespace):
    """Mark a bookmark as one rig's event, so another rig's export in the same scene leaves it out."""
    if not cmds.attributeQuery(RIG_ATTR, node=node, exists=True):
        cmds.addAttr(node, longName=RIG_ATTR, dataType="string")
    cmds.setAttr("%s.%s" % (node, RIG_ATTR), (namespace or "").strip(":"), type="string")


def for_rig(bookmarks, namespace):
    """The bookmarks an export of the rig in this namespace writes: its own and the ones every rig shares."""
    ns = (namespace or "").strip(":")
    out = []
    for b in bookmarks:
        owner = b["rig"] if "rig" in b else bookmark_rig(b["node"])
        if owner is None or owner == ns:
            out.append(b)
    return out


def read_bookmark_marks(node, text, problems=None):
    """The importer's marks on one bookmark: (track, source seconds or None, kept).

    kept is true while the bookmark still has the text the importer gave it (fo4AnnotationSourceText,
    or fo4AnnotationImportedEmpty on an empty event of an older import). A mark that cannot be read
    counts as absent; with a list as problems, a line naming the bookmark and the attribute is added."""
    track, source, kept = 0, None, False
    for attr in (TRACK_ATTR, SOURCE_TIME_ATTR, SOURCE_TEXT_ATTR, EMPTY_ATTR):
        try:
            if not cmds.attributeQuery(attr, node=node, exists=True):
                continue
            value = cmds.getAttr("%s.%s" % (node, attr))
            if attr == TRACK_ATTR:
                track = int(value or 0)
            elif attr == SOURCE_TIME_ATTR:
                source = float(value)
            elif attr == SOURCE_TEXT_ATTR:
                kept = kept or (value or "") == str(text)
            elif value:
                kept = True
        except Exception as exc:
            if problems is not None:
                problems.append("Bookmark %s: its attribute %s could not be read (%s); the event is written without it."
                                % (node, attr, exc))
    return track, source, kept


def import_bookmark_plan(clip):
    """Where the importer puts the clip's events: [{"track", "seconds", "text", "source_seconds", "clamped"}].

    seconds is the clip relative time of the bookmark. An event after the last frame or before 0 is moved
    onto the clip (clamped) and source_seconds keeps its source time; so does an event between frames
    (frame 19.5 of a mod clip). The 1e-5 s Havok Content Tools adds is 0.0003 frames and counts as on the
    frame. Every event keeps its source text on the bookmark (see read_bookmark_marks)."""
    fps = float(clip["fps"])
    duration = (len(clip["frames"]) - 1) / fps
    half = 0.5 / fps
    other = clip.get("annotation_tracks") or {}
    out = []
    by_track = [(0, list(clip.get("annotations") or []))] + [(int(k), list(v)) for k, v in sorted(other.items(), key=lambda kv: int(kv[0]))]
    for track, events in by_track:
        for t, text in events:
            src = float(t)
            clamped = src > duration + half or src < -half
            if clamped:
                keep = src
            else:
                frame = src * fps
                keep = src if abs(frame - round(frame)) > 1e-3 else None
            out.append({"track": track, "seconds": min(max(src, 0.0), duration), "text": text, "source_seconds": keep,
                        "clamped": clamped})
    return out


def bookmark_frame(seconds, start_frame, scene_fps):
    """Scene frame of a bookmark at clip time seconds, snapped to a frame within a thousandth of one
    (vanilla times carry float noise such as 0.03334)."""
    frame = start_frame + seconds * scene_fps
    if abs(frame - round(frame)) < 1e-3 * max(1.0, scene_fps / 30.0):
        frame = float(round(frame))
    return frame


def planned_bookmarks(clip, start_frame=0.0, scene_fps=None):
    """The bookmarks an import of clip makes, as read_bookmarks returns them, without a scene. For checks
    that run the exporter's conversion and validator over many clips (the validator census)."""
    scene_fps = float(scene_fps or clip["fps"])
    out = []
    for order, ev in enumerate(import_bookmark_plan(clip)):
        out.append({"frame": bookmark_frame(ev["seconds"], start_frame, scene_fps), "text": "" if ev["text"] is None else str(ev["text"]),
                    "node": None, "track": ev["track"], "source_seconds": ev["source_seconds"], "order": order,
                    "kept": True, "imported_empty": True})
    return out


def load_sequence_sidecar(fbx_path):
    """Member ranges of a sequence export, written by the exporter next to the FBX, or None."""
    if not fbx_path:
        return None
    path = os.path.splitext(fbx_path)[0] + ".sequence.json"
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r") as fh:
            return json.load(fh).get("segments") or []
    except Exception:
        return None


def bookmarks_to_events(clip_start, frame_count, clip_fps, scene_fps=None, bookmarks=None, segments=None, offset=0.0,
                       keep_offgrid=False):
    """The one conversion from timeline bookmarks to the events of one clip (exporter and toolkit).

    clip_start   first exported frame, counted at the clip frame rate
    frame_count  number of exported frames
    clip_fps     frame rate of the export
    scene_fps    frame rate the bookmarks are authored in (default: the scene's rate now)
    segments     sequence sidecar ranges ({"from": [a, b], "to": [c, d]}), or None
    offset       seconds added to every whole frame time except the last frame (HCT's +1e-5)
    keep_offgrid the range belongs to an imported clip: a bookmark between frames keeps its time

    A bookmark frame goes from scene frames to export frames, through the sequence ranges, is
    made relative to the clip start and rounded half up to a whole frame. Events on one frame
    keep the order their bookmarks were created in. A bookmark that carries the importer's
    exact source time (fo4AnnotationSourceTime) and still sits where the import put it gets
    that time back, also past the clip end or between frames. Any other bookmark outside the
    clip belongs to another clip; one that lies within one frame of either end is named in a
    warning, because it may have been meant for this clip. Text is passed through untouched.

    Returns (events, messages). events: dicts with time, text, track, frame, order, restored
    (the source time came back), past_end, kept (the text is still the imported text; also under
    the older key imported_empty), offgrid. messages: {"warnings": [...],
    "notes": [...]}, each line describing what was written."""
    if bookmarks is None:
        bookmarks = read_bookmarks()
    scene_fps = float(scene_fps or _scene_fps())
    clip_fps = float(clip_fps)
    to_export = clip_fps / scene_fps
    last = frame_count - 1
    duration = last / clip_fps
    events = []
    msgs = {"warnings": [], "notes": []}
    for idx, bm in enumerate(bookmarks):
        text = "" if bm.get("text") is None else str(bm["text"])
        export_frame = float(bm["frame"]) * to_export
        if segments is not None:
            moved = None
            for seg in segments:
                if seg["from"][0] - 0.5 <= export_frame <= seg["from"][1] + 0.5:
                    moved = seg["to"][0] + (export_frame - seg["from"][0])
                    break
            if moved is None:
                continue
            export_frame = moved
        rel = export_frame - clip_start
        frame = int(math.floor(rel + 0.5))
        source = bm.get("source_seconds")
        if source is not None:
            # The import put this bookmark on its source time, moved onto the clip when it lay outside.
            placed = min(max(float(source) * clip_fps, 0.0), float(last))
            if abs(rel - placed) > 0.5 + 1e-6:
                source = None        # moved since the import, or another range: the bookmark's frame counts
        if source is None and (frame < 0 or frame > last):
            if -1 <= frame <= last + 1:
                msgs["warnings"].append("Bookmark %r at clip frame %.3f lies just outside the clip (frames 0 to %d) and was not "
                                        "written. Move it onto the clip if it belongs to this one." % (text, rel, last))
            continue
        kept = bool(bm.get("kept") or bm.get("imported_empty"))
        ev = {"text": text, "track": int(bm.get("track", 0) or 0), "order": bm.get("order", idx), "restored": False,
              "past_end": False, "offgrid": False, "kept": kept, "imported_empty": kept, "frame": frame}
        if source is not None:
            ev["time"] = float(source)
            ev["restored"] = True
            ev["past_end"] = float(source) > duration + 0.5 / clip_fps or float(source) < -0.5 / clip_fps
            src_frame = float(source) * clip_fps
            if ev["past_end"]:
                msgs["notes"].append("Event %r written at its source time %.4f s, %s the clip (0 to %.4f s), as the imported clip "
                                     "had it." % (text, float(source), "after" if source > 0 else "before", duration))
            elif abs(src_frame - round(src_frame)) > 1e-3:
                ev["offgrid"] = True
                msgs["notes"].append("Event %r written at its source time %.4f s (frame %.3f), between frames as the imported clip "
                                     "had it." % (text, float(source), src_frame))
        elif abs(rel - frame) > 1e-3:
            if keep_offgrid and 0.0 <= rel <= last:
                ev["time"] = rel / clip_fps
                ev["offgrid"] = True
                msgs["notes"].append("Event %r written at clip frame %.3f, between frames as the imported clip had it." % (text, rel))
            else:
                ev["time"] = frame / clip_fps
                msgs["warnings"].append("Bookmark %r at clip frame %.3f is not on a whole frame; it was written at frame %d."
                                        % (text, rel, frame))
        else:
            ev["time"] = frame / clip_fps
        if offset and not ev["restored"] and not ev["offgrid"] and frame < last:
            ev["time"] += offset
        events.append(ev)
    events.sort(key=lambda e: (e["time"], e["order"]))
    return events, msgs


def bookmarks_to_annotations(clip_start, frame_count, clip_fps, scene_fps=None, bookmarks=None, segments=None, log=None, tracks=None,
                             offset=0.0, keep_offgrid=False):
    """Bookmarks as clip relative annotations [(seconds, text)] on track 0 (bookmarks_to_events does the work).

    With tracks (a dict) the events of every track go there as {track: [(seconds, text)]}, track 0
    included, and the return value still holds track 0. Without it, events of other tracks are
    written on track 0 and the log says so."""
    log = log or (lambda m: None)
    events, msgs = bookmarks_to_events(clip_start, frame_count, clip_fps, scene_fps, bookmarks, segments, offset, keep_offgrid)
    for line in msgs["warnings"]:
        log("  WARNING: " + line)
    for line in msgs["notes"]:
        log("  " + line)
    out = []
    for ev in events:
        item = (ev["time"], ev["text"])
        if not ev["text"].strip() or ev["text"] != ev["text"].strip():
            log("  WARNING: annotation %r at %.4f s has %s. It is written as it is; the validator reports it."
                % (ev["text"], ev["time"], "no text" if not ev["text"].strip() else "spaces or line breaks around the text"))
        if tracks is not None:
            tracks.setdefault(ev["track"], []).append(item)
            if ev["track"]:
                continue
        elif ev["track"]:
            log("  Annotation %r belongs to track %d. It is written on track 0, because the caller did not ask for tracks."
                % (ev["text"], ev["track"]))
        out.append(item)
    return out


TIME_RULES = ("E004",)     # blocking rules about an event's time; every other blocking rule judges its text


def text_rules():
    """Blocking rules that judge an event's own text: E001 empty, E002 whitespace, E005 no parameter, and any the
    rules table marks blocksExport later."""
    return sorted(blocking_rules() - set(TIME_RULES))


def exemptions(events):
    """Validator exemptions for events the importer recorded: {rule id: [(t, text)]}.

    An event whose text is still the imported text is exempt from every blocking rule about its text
    (vanilla has SoundStop, CameraShake and "SoundPlay." without a parameter, empty events and texts
    ending in a space): an untouched import is never refused for its own source. A source time that
    came back past the end is exempt from E004, and one between frames from W112."""
    out = {"E004": [], "W112": []}
    for rule in text_rules():
        out[rule] = []
    for ev in events:
        if ev.get("kept") or ev.get("imported_empty"):
            for rule in text_rules():
                out[rule].append((ev["time"], ev["text"]))
        if ev.get("restored") and ev.get("past_end"):
            out["E004"].append((ev["time"], ev["text"]))
        if ev.get("restored") or ev.get("offgrid"):
            out["W112"].append((ev["time"], ev["text"]))
    return out


def bookmarks_to_annotation_tracks(clip_start, frame_count, clip_fps, scene_fps=None, bookmarks=None, segments=None, log=None):
    """Bookmarks as {track index: [(seconds, text)]}, with each event on the HKX annotation track
    it was imported from (the bookmark attribute fo4AnnotationTrack, 0 when absent).

    For the exporter: write result[0] as the clip's annotations and the other keys as
    clip["annotation_tracks"]. Same arguments and time math as bookmarks_to_annotations.
    """
    tracks = {}
    bookmarks_to_annotations(clip_start, frame_count, clip_fps, scene_fps, bookmarks, segments, log, tracks=tracks)
    tracks.setdefault(0, [])
    return tracks


def set_bookmark_track(node, track):
    """Store the HKX annotation track on a bookmark. Track 0 needs no attribute."""
    if not track and not cmds.attributeQuery(TRACK_ATTR, node=node, exists=True):
        return
    if not cmds.attributeQuery(TRACK_ATTR, node=node, exists=True):
        cmds.addAttr(node, longName=TRACK_ATTR, attributeType="long", defaultValue=0)
    cmds.setAttr("%s.%s" % (node, TRACK_ATTR), int(track))


def set_bookmark_imported_empty(node):
    """Mark a bookmark the importer made for an event with empty text, so the export writes it back."""
    if not cmds.attributeQuery(EMPTY_ATTR, node=node, exists=True):
        cmds.addAttr(node, longName=EMPTY_ATTR, attributeType="bool", defaultValue=False)
    cmds.setAttr("%s.%s" % (node, EMPTY_ATTR), True)


def set_bookmark_source_text(node, text):
    """Remember the source text of an event kept as it was although the rules reject it (whitespace in it).
    The export writes it back while the bookmark still has that text."""
    if not cmds.attributeQuery(SOURCE_TEXT_ATTR, node=node, exists=True):
        cmds.addAttr(node, longName=SOURCE_TEXT_ATTR, dataType="string")
    cmds.setAttr("%s.%s" % (node, SOURCE_TEXT_ATTR), str(text), type="string")


def set_bookmark_source_time(node, seconds):
    """Store the event's time in the source clip on a bookmark the importer moved onto the clip."""
    if not cmds.attributeQuery(SOURCE_TIME_ATTR, node=node, exists=True):
        cmds.addAttr(node, longName=SOURCE_TIME_ATTR, attributeType="double", defaultValue=0.0)
    cmds.setAttr("%s.%s" % (node, SOURCE_TIME_ATTR), float(seconds))


def create_bookmark(frame, text, color=BOOKMARK_COLOR):
    """Create one timeline bookmark. Returns the node name."""
    _ensure_plugin()
    if not cmds.about(batch=True):
        try:
            from maya.plugin.timeSliderBookmark.timeSliderBookmark import createBookmark
            node = createBookmark(name=text, start=frame, stop=frame, color=color)
            if node:
                return node
        except Exception:
            pass
    # The manager module needs the Maya UI. Build the node by hand, as a .ma file stores it.
    node = cmds.createNode("timeSliderBookmark", skipSelect=True)
    cmds.setAttr(node + ".name", text, type="string")
    cmds.setAttr(node + ".timeRangeStart", frame)
    cmds.setAttr(node + ".timeRangeStop", frame)
    try:
        cmds.setAttr(node + ".color", color[0], color[1], color[2], type="double3")
    except Exception:
        pass
    return node


def annotations_to_bookmarks(annotations, start_frame, clip_fps, scene_fps=None, replace_in_range=False, frame_count=None, track=0,
                             rig=None):
    """Create a bookmark for each (seconds, text). Returns the created node names.

    The bookmark frame is start_frame + seconds * scene_fps, snapped to a frame when it is
    within a thousandth of one (vanilla times carry float noise such as 0.03334).
    replace_in_range first deletes bookmarks inside the clip's range. rig (a namespace, "" for the rig without one) marks
    the bookmarks as that rig's events, and replace_in_range then spares the bookmarks of other rigs.
    """
    scene_fps = float(scene_fps or _scene_fps())
    if replace_in_range and frame_count:
        end = start_frame + (frame_count - 1) * scene_fps / float(clip_fps)
        doomed = [b["node"] for b in read_bookmarks() if start_frame - 0.5 <= b["frame"] <= end + 0.5]
        if rig is not None:
            doomed = [n for n in doomed if bookmark_rig(n) in (None, (rig or "").strip(":"))]
        if doomed:
            cmds.delete(doomed)
    created = []
    for seconds, text in annotations:
        node = create_bookmark(bookmark_frame(seconds, start_frame, scene_fps), text)
        if track:
            set_bookmark_track(node, track)
        if rig is not None:
            set_bookmark_rig(node, rig)
        created.append(node)
    return created


def load_vocabulary(path=None):
    """The editable event list: {"groups": [{"name", "events": [{"text", "note"}]}], "all_known_events": [...]}."""
    with open(path or VOCABULARY_FILE, "r") as fh:
        return json.load(fh)


def vocabulary_words(path=None):
    """Flat sorted list of event strings and prefixes for a completer."""
    try:
        data = load_vocabulary(path)
    except Exception:
        return []
    words = set()
    for group in data.get("groups", []):
        for ev in group.get("events", []):
            words.add(ev["text"] if isinstance(ev, dict) else str(ev))
    for w in data.get("all_known_events", []):
        words.add(w)
    return sorted(words, key=lambda s: s.lower())


# --------------------------------------------------------------------------- editing (F4 Toolkit annotation editor)

EXPORTER_DATA_NODE = "haxGameExporterData"


def exporter_clips():
    """Clips of the Hax Game Exporter stored in this scene: [{"name", "start", "end"}], or []."""
    try:
        if not cmds.objExists(EXPORTER_DATA_NODE) or not cmds.attributeQuery("clipData", node=EXPORTER_DATA_NODE, exists=True):
            return []
        data = json.loads(cmds.getAttr(EXPORTER_DATA_NODE + ".clipData") or "[]")
    except Exception:
        return []
    out = []
    for c in data if isinstance(data, list) else []:
        try:
            out.append({"name": str(c.get("name", "")), "start": float(c["start"]), "end": float(c["end"])})
        except Exception:
            continue
    return out


def bookmarks_in_range(start=None, end=None):
    """Bookmarks whose frame lies in [start, end]. None means no limit on that side."""
    return [b for b in read_bookmarks()
            if (start is None or b["frame"] >= start - 1e-6) and (end is None or b["frame"] <= end + 1e-6)]


def edit_bookmark(node, text=None, frame=None):
    """Change a bookmark's event text, its frame, or both. One undo step."""
    cmds.undoInfo(openChunk=True, chunkName="FO4 edit annotation")
    try:
        if text is not None:
            cmds.setAttr(node + ".name", str(text), type="string")
        if frame is not None:
            cmds.setAttr(node + ".timeRangeStart", float(frame))
            cmds.setAttr(node + ".timeRangeStop", float(frame))
    finally:
        cmds.undoInfo(closeChunk=True)


def delete_bookmarks(nodes):
    nodes = [n for n in nodes if cmds.objExists(n)]
    if nodes:
        cmds.delete(nodes)
    return len(nodes)


def vocabulary_notes(path=None):
    """{event text: note} for the curated groups of the vocabulary file."""
    try:
        data = load_vocabulary(path)
    except Exception:
        return {}
    out = {}
    for group in data.get("groups", []):
        for ev in group.get("events", []):
            if isinstance(ev, dict) and ev.get("note"):
                out[ev["text"]] = "%s: %s" % (group.get("name", ""), ev["note"])
    return out


# --------------------------------------------------------------------------- validation (rule set of docs/research/16)

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
RULES_FILE = os.path.join(DATA_DIR, "annotation_validation_rules.json")
PARAMS_FILE = os.path.join(DATA_DIR, "annotation_params.json")
_cache = {}

# Event heads that need a parameter after the dot (rule E005), lower case.
PARAM_HEADS = ("soundplay", "soundplayat", "soundstop", "animobjload", "animobjdraw", "cullbone", "uncullbone",
               "cullfurniturebone", "uncullfurniturebone", "camerashake", "faceemotion", "syncdeferdeath",
               "startanimatedcamera", "weaponattach")
_TEXT_OK = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.,:-")


def _load(path):
    stamp = (path, os.path.getmtime(path) if os.path.exists(path) else 0)
    if stamp not in _cache:
        with open(path, "r", encoding="utf-8") as fh:
            _cache[stamp] = json.load(fh)
    return _cache[stamp]


def validation_rules():
    """{"clipTypes": {...}, "rules": [{"id", "severity", "check", "message", "confidence", ...}]}."""
    return _load(RULES_FILE)


def parameter_lists():
    """{"seen": {event: [values]}, "records": {"SNDR": [...], "ANIO": [...]}, "bones": {"3rd": [...], "1st": [...]}}."""
    return _load(PARAMS_FILE)


def _vocab():
    return _load(VOCABULARY_FILE)


def split_event(text):
    """(head, parameter or None) split at the first dot, as the engine does."""
    text = str(text)
    if "." in text:
        head, param = text.split(".", 1)
        return head, param
    return text, None


def _known_heads():
    key = ("heads", id(_vocab()))
    if key not in _cache:
        c = _vocab().get("canonical") or {}
        _cache[key] = dict((k, v) for k, v in c.items() if v.get("family") != "invalid")
    return _cache[key]


def canonical_head(head):
    """The canonical spelling of an event head, or None when the head is not a known event."""
    entry = _known_heads().get(str(head).strip().lower())
    return entry["name"] if entry else None


def canonical_text(text):
    """text with its event head in the canonical spelling (the parameter is kept as written)."""
    head, param = split_event(str(text).strip())
    canon = canonical_head(head) or head
    return canon if param is None else canon + "." + param


def clip_types(clip_name):
    """Clip types from the export name (rules file clipTypes): a set such as {"reload"}."""
    import re
    low = os.path.splitext(os.path.basename(str(clip_name or "")))[0].lower()
    out = set()
    for kind, spec in validation_rules().get("clipTypes", {}).items():
        if low and re.search(spec["pattern"], low) and not (spec.get("exclude") and re.search(spec["exclude"], low)):
            out.add(kind)
    return out


CLIP_TYPE_LABELS = {"fire": "Fire", "boltCharge": "Bolt charge", "reload": "Reload", "throw": "Throw", "meleeAttack": "Melee attack",
                    "equip": "Equip", "locomotionCycle": "Locomotion cycle", "paired": "Paired"}


def _edit_distance(a, b, limit=3):
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _sndr_set():
    key = ("sndr", id(parameter_lists()))
    if key not in _cache:
        p = parameter_lists()
        _cache[key] = set(s.lower() for s in p["records"].get("SNDR", [])) | set(s.lower() for s in p["seen"].get("SoundPlay", []))
    return _cache[key]


def _anio_set():
    key = ("anio", id(parameter_lists()))
    if key not in _cache:
        p = parameter_lists()
        _cache[key] = (set(s.lower() for s in p["records"].get("ANIO", [])) | set(s.lower() for s in p["seen"].get("AnimObjLoad", []))
                       | set(s.lower() for s in p["seen"].get("AnimObjDraw", [])))
    return _cache[key]


def plugin_paths():
    """Plugins the user pointed the annotation tools at (optionVar fo4AnnotationPlugins, FO4_ANNOTATION_PLUGINS)."""
    paths = []
    for text in (os.environ.get("FO4_ANNOTATION_PLUGINS", ""),):
        paths += [x for x in text.split(";") if x.strip()]
    try:
        if cmds.optionVar(exists=PLUGINS_OPTION):
            paths += [x for x in (cmds.optionVar(query=PLUGINS_OPTION) or "").split(";") if x.strip()]
    except Exception:
        pass
    return [p.strip() for p in paths if os.path.isfile(p.strip())]


def set_plugin_paths(paths):
    """Remember plugins whose ANIO and SNDR editor IDs the validator accepts (an empty list clears it)."""
    cmds.optionVar(stringValue=(PLUGINS_OPTION, ";".join(paths or [])))
    _cache.pop("plugin_names", None)
    return plugin_paths()


def plugin_names(paths=None):
    """{"ANIO": set, "SNDR": set} of lower case editor IDs from the plugins (maya_fo4.plugin_reader, read only)."""
    paths = plugin_paths() if paths is None else list(paths)
    key = ("plugin_names", tuple(sorted(paths)), tuple(os.path.getmtime(p) for p in sorted(paths) if os.path.isfile(p)))
    if key not in _cache:
        out = {"ANIO": set(), "SNDR": set()}
        try:
            from . import plugin_reader
            for path in paths:
                try:
                    plugin = plugin_reader.Plugin(path, types=("ANIO", "SNDR"))
                except Exception:
                    continue
                for kind in out:
                    for rec in plugin.records.get(kind, []):
                        edid = getattr(rec, "edid", None)
                        edid = edid() if callable(edid) else edid
                        if edid:
                            out[kind].add(str(edid).lower())
        except Exception:
            pass
        _cache[key] = out
    return _cache[key]


def blocking_rules():
    """Rule ids that stop an export, from the rules table (blocksExport)."""
    return set(r["id"] for r in validation_rules().get("rules", []) if r.get("blocksExport"))


def _rule(rule_id):
    for r in validation_rules().get("rules", []):
        if r["id"] == rule_id:
            return r
    return {"id": rule_id, "severity": "warning", "message": "", "confidence": ""}


def _bone_list(params, skeleton):
    """Bone names CullBone may name for a skeleton kind. The vocabulary lists the human skeletons; the power armor
    kinds take their bones from skeleton_data."""
    if skeleton in ("pa3rd", "pa1st"):
        from . import skeleton_data
        return list(skeleton_data.get(skeleton).bones)
    return params["bones"].get(skeleton) or params["bones"].get("3rd", [])


def validate_clip_annotations(annotations, duration, clip_name="", fps=30.0, clip_type=None, skeleton="3rd", tracks=None,
                              exempt=None, plugins=None):
    """Check a clip's annotations against the rule set (data/annotation_validation_rules.json).

    annotations  [(seconds, text)] on track 0, clip relative
    duration     clip duration in seconds (last frame time)
    clip_name    export name; the clip type comes from it (clipTypes patterns) unless clip_type is given
    fps          export frame rate, for the half frame limits and the whole frame check
    clip_type    None, one type ("reload") or a list of types; overrides the name
    skeleton     "3rd" or "1st": the bone list for CullBone
    tracks       optional {track index: [(seconds, text)]} for events on other tracks (hint H201)
    exempt       optional {rule id: [(seconds, text)]} for events the importer recorded (exemptions()): an event
                 still holding its imported text raises no blocking text rule (E001, E002, E005), a source time
                 past the end (E004) becomes a note, and a recorded source time between frames raises no W112
    plugins      plugin paths whose ANIO and SNDR editor IDs count as known (default: plugin_paths())

    Returns {"errors": [text], "warnings": [text], "hints": [text], "notes": [text], "items": [{"id", "severity",
    "message", "confidence", "time", "text", "fix", "blocks"}], "clip_types": [..], "blocking": [text]}. "fix" is the
    corrected text when the rule has a one click fix (canonical spelling, a typo, a trim), else None. "blocks" is
    true for the rules the table marks blocksExport (the exporter refuses to write those); "blocking" lists them.
    """
    fps = float(fps or 30.0)
    half = 0.5 / fps
    if clip_type:
        types = set([clip_type] if isinstance(clip_type, str) else clip_type)
    else:
        types = clip_types(clip_name)
    known = _known_heads()
    params = parameter_lists()
    bones = set(b.lower() for b in _bone_list(params, skeleton))
    items = []
    exempt = exempt or {}
    names = plugin_names(plugins)

    def is_exempt(rule_id, t, text):
        return any(abs(float(t) - float(t2)) < 1e-6 and str(text) == str(x2) for t2, x2 in exempt.get(rule_id) or [])

    def add(rule_id, message=None, t=None, text=None, fix=None, severity=None):
        r = _rule(rule_id)
        sev = severity or r.get("severity", "warning")
        blocks = bool(r.get("blocksExport"))
        if t is not None and is_exempt(rule_id, t, text):
            sev, blocks = "note", False
            message = (message or r.get("message", "")) + " Kept as the imported clip had it."
        items.append({"id": rule_id, "severity": sev, "message": message or r.get("message", ""),
                      "confidence": r.get("confidence", ""), "time": t, "text": text, "fix": fix, "blocks": blocks})

    parsed = []
    seen = {}
    for t, text in annotations:
        t = float(t)
        raw = "" if text is None else str(text)
        if not raw.strip():
            add("E001", t=t, text=raw)
            continue
        if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in raw):
            # Whitespace anywhere (leading, trailing or inside, "Foot Left") or a control character: an event
            # name is one word with an optional .parameter, and this blocks the export.
            add("E002", "Remove the spaces, tabs or line breaks from the text; an event name is one word with an optional "
                        ".parameter.", t, raw, fix="".join(ch for ch in raw if not (ch.isspace() or ord(ch) < 32 or ord(ch) == 127)))
        clean = "".join(ch for ch in raw.strip() if not ch.isspace())
        if any(ch not in _TEXT_OK for ch in clean):
            add("E003", t=t, text=raw)
        if t < -1e-9 or t > duration + half:
            add("E004", "Annotation at %.4f s lies outside the clip (0 to %.4f s) and never fires." % (t, duration), t, raw)
        head, param = split_event(clean)
        low = head.lower()
        entry = known.get(low)
        if low in PARAM_HEADS and not (param or "").strip():
            add("E005", "%s needs a parameter: %s.<value>." % (head, entry["name"] if entry else head), t, raw)
        if param is None and low in _sndr_set() and (entry is None or entry.get("family") in ("other", "invalid")):
            add("E006", "%s is a sound EditorID without the SoundPlay. prefix; it will not play." % head, t, raw, fix="SoundPlay." + head)
        if low == "camerashake" and param:
            parts = param.split(",")
            ok = len(parts) in (2, 3)
            for p in parts:
                try:
                    float(p)
                except ValueError:
                    ok = False
            if not ok:
                add("E007", t=t, text=raw)
        if entry is None and not (param is None and low in _sndr_set()):
            best, dist = None, 99
            if len(low) >= 5:
                for k, v in known.items():
                    if v.get("graphOnly"):
                        continue
                    d = _edit_distance(low, k, 2)
                    if d < dist:
                        best, dist = v["name"], d
            if best and dist <= 2:
                add("E008", "Probable typo of %s; the misspelt event never fires." % best, t, raw,
                    fix=best if param is None else best + "." + param)
            else:
                add("W102", "Unknown event: no vanilla graph declares %s, so it only works with a custom behavior or a plugin "
                            "that sinks it." % head, t, raw)
        elif entry is not None:
            if head != entry["name"]:
                add("W101", "Use the canonical spelling %s." % entry["name"], t, raw, fix=entry["name"] if param is None else entry["name"] + "." + param)
            if entry.get("graphOnly"):
                add("W103", "%s is an input event the game sends to the behavior graph; annotating it can retrigger graph "
                            "transitions." % entry["name"], t, raw)
        if low in ("soundplay", "soundstop", "soundplayat") and param:
            sid = param.split(".")[0]
            if sid.lower() not in _sndr_set() and sid.lower() not in names["SNDR"]:
                add("W108", "Sound descriptor %s is not in the vanilla game%s; fine when your plugin defines it."
                    % (sid, " or the plugins you named" if plugin_paths() else ""), t, raw, severity="hint")
        if low in ("animobjload", "animobjdraw", "animobjunequip") and param and param.lower() not in _anio_set() \
                and param.lower() not in names["ANIO"]:
            add("W109", "Animation object %s is not in the vanilla game%s; fine when your plugin defines it."
                % (param, " or the plugins you named" if plugin_paths() else ""), t, raw, severity="hint")
        if low in ("cullbone", "uncullbone") and param and param.lower() not in bones:
            add("W110", "Bone %s is not a skeleton bone; fine only if the weapon NIF has a node of that name." % param, t, raw)
        key = (round(t, 6), clean)
        if key in seen:
            add("W111", "Duplicate of another %s at the same time; it may fire twice." % clean, t, raw)
        seen[key] = True
        if abs(t * fps - round(t * fps)) > 1e-3 and abs(t - duration) > 1e-6 and not is_exempt("W112", t, raw):
            add("W112", "Not on a whole frame at %g fps (frame %.3f). Snap it to a whole frame." % (fps, t * fps), t, raw)
        parsed.append((t, low, (param or ""), clean))

    lows = [p[1] for p in parsed]

    def times(name, param=None):
        return [p[0] for p in parsed if p[1] == name and (param is None or p[2].lower() == param.lower())]
    if "fire" in types and "weaponfire" not in lows:
        add("E101")
    if "reload" in types:
        if "reloadcomplete" not in lows:
            add("E102")
        if "reloadend" not in lows:
            add("W104")
        for tc in times("reloadcomplete"):
            if any(tc >= te for te in times("reloadend")) or tc > duration - half:
                add("W105", t=tc, text="reloadComplete")
        ends = times("reloadend")
        if ends and not any(abs((ends[0] - s) * fps - 1.0) < 0.01 for s in times("initiatestart")):
            add("H205")
    if "throw" in types and not (times("weaponattach", "2") and times("weaponfire", "2")):
        add("E103")
    if "meleeAttack" in types:
        if "hitframe" not in lows:
            add("E104")
        elif not ("weaponswing" in lows and "prehitframe" in lows):
            add("W114")
    if "equip" in types and "weapondraw" in lows:
        add("W113")
    for t, low, param, text in parsed:
        if low == "animobjdraw" and not any(t2 <= t + 1e-9 for t2 in times("animobjload", param)):
            add("W106", "%s without AnimObjLoad.%s at or before it: the object is drawn before it is loaded." % (text, param), t, text)
        if low == "cullbone" and not any(t2 >= t - 1e-9 for t2 in times("uncullbone", param)):
            add("W107", "%s without a later UncullBone.%s: the bone stays hidden after the clip unless another clip unculls it."
                % (text, param), t, text)
        if low == "weaponattach" and not any(t2 > t for t2 in times("weaponfire", param)):
            add("W115", "%s should be followed by weaponFire.%s." % (text, param), t, text)
    if "locomotionCycle" in types:
        for foot, sync in (("footleft", "syncleft"), ("footright", "syncright")):
            for t in times(foot):
                if not any(abs(t - s) < half for s in times(sync)):
                    add("H204", t=t, text=foot)
    for a, b in (("headtrackingoff", "headtrackingon"), ("startanimatedcamera", "endanimatedcamera"), ("animobjload", "animobjunequip")):
        if a in lows and b not in lows:
            add("H206", "%s opens a state this clip does not close (%s); fine for a clip in a sequence that closes it later."
                % (canonical_head(a) or a, canonical_head(b) or b))
    if times("syncdeferdeath", "enter") and not times("syncdeferdeath", "exit"):
        add("H206", "SyncDeferDeath.Enter without SyncDeferDeath.Exit; fine for a clip in a sequence that closes it later.")
    if "paired" in types:
        for t in times("pairend"):
            if not any(abs(t - s) < half for s in times("pairedstop")):
                add("H207", t=t, text="PairEnd")
    if tracks and any(int(k) != 0 and v for k, v in tracks.items()):
        add("H201", "Events on annotation tracks other than 0 (%s). Vanilla keeps all but 13 of 22,764 events on track 0."
            % ", ".join(str(k) for k, v in sorted(tracks.items(), key=lambda kv: int(kv[0])) if int(k) and v))
    if abs(fps - 30.0) > 1e-6:
        add("H208")

    def line(it):
        where = ("%.4f s %s: " % (it["time"], it["text"])) if it["time"] is not None else ""
        return "%s%s (%s, %s)" % (where, it["message"], it["id"], it["confidence"])
    order = {"error": 0, "warning": 1, "hint": 2, "note": 3}
    items.sort(key=lambda it: (order.get(it["severity"], 4), it["time"] if it["time"] is not None else -1.0))
    return {"errors": [line(i) for i in items if i["severity"] == "error"],
            "warnings": [line(i) for i in items if i["severity"] == "warning"],
            "hints": [line(i) for i in items if i["severity"] == "hint"],
            "notes": [line(i) for i in items if i["severity"] == "note"],
            "blocking": [line(i) for i in items if i.get("blocks")],
            "items": items, "clip_types": sorted(types)}


def validate_annotations(annotations, duration, clip_name="", fps=30.0, clip_type=None, skeleton="3rd", tracks=None,
                         exempt=None, plugins=None):
    """The exporter's entry point. Same rules and result as validate_clip_annotations."""
    return validate_clip_annotations(annotations, duration, clip_name, fps, clip_type, skeleton, tracks, exempt, plugins)


# --------------------------------------------------------------------------- parameter pickers

PICKER_KINDS = {
    "soundplay": "SNDR", "soundstop": "SNDR", "soundplayat": "SNDR", "animobjload": "ANIO", "animobjdraw": "ANIO",
    "animobjunequip": "ANIO", "cullbone": "bone", "uncullbone": "bone", "camerashake": "CameraShake",
    "faceemotion": "FaceEmotion", "syncdeferdeath": "SyncDeferDeath", "weaponfire": "weaponFire", "weaponattach": "weaponAttach",
    "startanimatedcamera": "StartAnimatedCamera", "cullfurniturebone": "CullFurnitureBone", "uncullfurniturebone": "UncullFurnitureBone",
}


def parameter_choices(head, skeleton="3rd"):
    """Values to offer for an event's parameter: values used in vanilla clips first (most used first), then the
    full vanilla record list (SNDR, ANIO) or the skeleton bones. [] when the event takes no parameter.
    The editor always accepts free text as well."""
    low = str(head).lower()
    kind = PICKER_KINDS.get(low)
    if not kind:
        return []
    p = parameter_lists()
    out = []
    have = set()

    def extend(values):
        for v in values:
            if v and v not in have:
                have.add(v)
                out.append(v)
    extend(p["seen"].get(canonical_head(head) or head, []))
    if kind == "SNDR":
        extend(p["seen"].get("SoundPlay", []))
        extend(p["records"].get("SNDR", []))
    elif kind == "ANIO":
        extend(p["seen"].get("AnimObjLoad", []))
        extend(p["seen"].get("AnimObjDraw", []))
        extend(p["records"].get("ANIO", []))
    elif kind == "bone":
        extend(p["seen"].get("CullBone", []))
        extend(_bone_list(p, skeleton))
    else:
        extend(p["seen"].get(kind, []))
    return out


# --------------------------------------------------------------------------- typical sets

# Positions follow the Skyrim preset files (skyrim_annotation_presets\<name>.json): "frame0" is the clip start,
# "frameEnd" its last frame, "frameX" is the anchor (the current frame), each with an optional +N or -N in
# frames. "plantLeft" and "plantRight" are the foot plants found on the game feet. "every" repeats an event
# every N frames to the end. Timings are the most common vanilla gaps at 30 fps (typical_timing in
# annotation_vocabulary.json).
TYPICAL_SETS = {
    "reload": {"description": "Reload: reloadComplete 5 frames before reloadEnd, initiateStart 1 frame before reloadEnd, reloadEnd "
                              "6 frames before the end. Move reloadComplete to the frame the magazine seats.",
               "annotations": [{"position": "frameEnd-11", "text": "reloadComplete"}, {"position": "frameEnd-7", "text": "initiateStart"},
                               {"position": "frameEnd-6", "text": "reloadEnd"}]},
    "fire_single": {"description": "Single shot: weaponFire on the first frame, as in 141 of 240 vanilla single shots.",
                    "annotations": [{"position": "frame0", "text": "weaponFire"}]},
    "fire_auto": {"description": "Automatic fire: weaponFire every 3 frames from the first frame, the most common vanilla spacing.",
                  "annotations": [{"position": "frame0", "text": "weaponFire", "every": 3}]},
    "melee": {"description": "Melee attack: HitFrame on the current frame (frame 15 of the clip when the current frame is outside it), "
                             "weaponSwing and preHitFrame 5 frames before, attackStop 21 frames after.",
              "annotations": [{"position": "frameX-5", "text": "weaponSwing"}, {"position": "frameX-5", "text": "preHitFrame"},
                              {"position": "frameX", "text": "HitFrame"}, {"position": "frameX+21", "text": "attackStop"}]},
    "footsteps": {"description": "Footsteps with sync points: FootLeft and SyncLeft on each left foot plant, FootRight and SyncRight on "
                                 "each right foot plant. A plant is a low point of the game foot in the range.",
                  "annotations": [{"position": "plantLeft", "text": "FootLeft"}, {"position": "plantLeft", "text": "SyncLeft"},
                                  {"position": "plantRight", "text": "FootRight"}, {"position": "plantRight", "text": "SyncRight"}]},
    "paired": {"description": "Paired clip end: PairEnd, pairedStop and ReevaluateGraphState on the last frame, together as in 81 of "
                              "83 vanilla paired clips.",
               "annotations": [{"position": "frameEnd", "text": "PairEnd"}, {"position": "frameEnd", "text": "pairedStop"},
                               {"position": "frameEnd", "text": "ReevaluateGraphState"}]},
    "throw": {"description": "Throw: weaponAttach.2 on the current frame and weaponFire.2 14 frames later, the most common vanilla gap.",
              "annotations": [{"position": "frameX", "text": "weaponAttach.2"}, {"position": "frameX+14", "text": "weaponFire.2"}]},
}
TYPICAL_LABELS = {"reload": "Reload", "fire_single": "Fire, single shot", "fire_auto": "Fire, automatic", "melee": "Melee attack",
                  "footsteps": "Footsteps with sync points", "paired": "Paired clip end", "throw": "Throw"}


def detect_foot_plants(start, end, namespace=None, min_gap=6):
    """Frames where each game foot reaches a low point: {"left": [frames], "right": [frames]}. Empty without game feet."""
    from . import scene as scenemod
    out = {"left": [], "right": []}
    try:
        gs = scenemod.find_game_skeleton(namespace=namespace)
    except Exception:
        return out
    feet = {}
    for i, name in gs.names.items():
        if name in ("LLeg_Foot", "RLeg_Foot"):
            feet["left" if name.startswith("L") else "right"] = gs.joints[i]
    frames = list(range(int(round(start)), int(round(end)) + 1))
    if len(frames) < 3:
        return out
    for side, joint in feet.items():
        h = [cmds.getAttr(joint + ".worldMatrix[0]", time=f)[13] for f in frames]
        lo, hi = min(h), max(h)
        limit = lo + 0.25 * (hi - lo)
        picks = []
        for k in range(len(frames)):
            if h[k] > limit + 1e-9:
                continue
            a = h[k - 1] if k > 0 else float("inf")
            b = h[k + 1] if k + 1 < len(h) else float("inf")
            if h[k] <= a and h[k] <= b:
                if picks and frames[k] - picks[-1] < min_gap:
                    continue
                picks.append(frames[k])
        out[side] = picks
    return out


def _resolve_position(pos, start, end, anchor):
    import re
    m = re.match(r"^(frame0|frameEnd|frameX3|frameX2|frameX)([+-]\d+)?$", str(pos))
    if not m:
        return None
    base = {"frame0": start, "frameEnd": end}.get(m.group(1), anchor)
    return float(base) + (int(m.group(2)) if m.group(2) else 0)


def typical_set(kind, start, end, anchor=None, namespace=None, preset=None):
    """Events of a typical set for the clip range [start, end]: [(frame, text)], sorted, inside the range.

    kind is a key of TYPICAL_SETS, or None with preset given as a dict in the same format (also the
    format of the Skyrim preset files). anchor is the frame for frameX (default: the current frame, or
    start + 15 when that is outside the range).
    """
    spec = preset or TYPICAL_SETS[kind]
    if anchor is None:
        anchor = cmds.currentTime(query=True)
    if not (start <= anchor <= end):
        anchor = min(end, start + 15)
    plants = None
    out = []
    for a in spec.get("annotations", []):
        pos = a.get("position", "frame0")
        if pos in ("plantLeft", "plantRight"):
            if plants is None:
                plants = detect_foot_plants(start, end, namespace)
            frames = plants["left" if pos == "plantLeft" else "right"]
        else:
            f = _resolve_position(pos, start, end, anchor)
            frames = [] if f is None else [f]
            if a.get("every") and frames:
                step = int(a["every"])
                frames = [frames[0] + k * step for k in range(int((end - frames[0]) // step) + 1)]
        for f in frames:
            if start - 1e-6 <= f <= end + 1e-6:
                out.append((float(f), a["text"]))
    out.sort(key=lambda x: x[0])
    return out


def insert_typical_set(kind, start, end, anchor=None, namespace=None, skip_existing=True):
    """Create the bookmarks of a typical set. One undo step. Returns the created node names.
    skip_existing leaves out an event that already has a bookmark with the same text on the same frame."""
    events = typical_set(kind, start, end, anchor, namespace)
    have = set((round(b["frame"], 3), b["text"].lower()) for b in bookmarks_in_range(start, end)) if skip_existing else set()
    made = []
    cmds.undoInfo(openChunk=True, chunkName="FO4 insert annotations")
    try:
        for f, text in events:
            if (round(f, 3), text.lower()) not in have:
                made.append(create_bookmark(f, text))
    finally:
        cmds.undoInfo(closeChunk=True)
    return made


def validate_bookmarks(start, end, clip_name="", fps=None, clip_type=None, skeleton="3rd"):
    """Validate the bookmarks inside a scene frame range as one clip. Returns the validate_clip_annotations result,
    with each item's "node" set to the bookmark it came from (None for clip level items)."""
    sfps = _scene_fps()
    fps = float(fps or sfps)
    marks = bookmarks_in_range(start, end)
    ann = [((b["frame"] - start) / sfps, b["text"]) for b in marks if not b.get("track")]
    tracks = {}
    for b in marks:
        if b.get("track"):
            tracks.setdefault(b["track"], []).append(((b["frame"] - start) / sfps, b["text"]))
    kept = [((b["frame"] - start) / sfps, b["text"]) for b in marks if b.get("kept") or b.get("imported_empty")]
    exempt = {rule: kept for rule in text_rules()} if kept else None    # events still holding the imported text
    res = validate_clip_annotations(ann, (end - start) / sfps, clip_name, fps, clip_type, skeleton, tracks or None, exempt)
    for it in res["items"]:
        it["node"] = None
        if it["time"] is not None:
            for b in marks:
                if abs((b["frame"] - start) / sfps - it["time"]) < 1e-6 and (it["text"] is None or b["text"] == it["text"]
                                                                             or b["text"].lower() == str(it["text"]).lower()):
                    it["node"] = b["node"]
                    break
    return res
