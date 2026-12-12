"""Find the Fallout 4 game skeleton in a Maya scene.

The base scene tags every game joint with fo4BoneName, fo4HkxBoneName and fo4HkxIndex
(-1 for helper bones that no animation drives). A rig scene may add an object set named
FO4_ExportJoints or a node named fo4RigInfo. This module reads all three and never
relies on a world position, a group rotation or a bare short name.

Every lookup is relative to one character: a namespace ("" is the root namespace). Two
rigs in one scene are told apart by namespace only, and a lookup that cannot decide
raises instead of guessing. Temporary copies the Hax exporter builds (the sequence group
and the namespace-free duplicate) are never taken for the character.
"""
import maya.cmds as cmds

from . import skeleton_data

EXPORT_SET = "FO4_ExportJoints"
RIG_INFO = "fo4RigInfo"
GAME_SPACE = "fo4_game_space"
INDEX_ATTR = "fo4HkxIndex"
ALLOW_TRANSLATE_ATTR = "fo4AllowTranslate"
REST_MATRIX_ATTR = "fo4RestLocalMatrix"
HKX_NAME_ATTR = "fo4HkxBoneName"
SEQUENCE_TEMP_GROUP = "haxSequenceExport_GRP"     # HaxGameExporter.SEQUENCE_TEMP_GROUP


class GameSkeleton(object):
    """The game joints found for one character: bone index -> long joint name."""

    def __init__(self):
        self.joints = {}          # bone index (third person numbering) -> long name
        self.names = {}           # bone index -> HKX bone name from the joint attribute
        self.namespace = ""
        self.game_space = None    # long name of the game space node, or None
        self.source = ""          # how the joints were found
        self.kind = None          # skeleton_data kind: "3rd", "1st", "pa3rd" or "pa1st"
        self.family = "human"     # "human" or "pa" (power armor), by the joints' bone names
        self.rig_info = None      # the character's fo4RigInfo node, or None

    def joint_for(self, index):
        return self.joints.get(index)


def namespace_of(node):
    short = node.split("|")[-1]
    return short.rsplit(":", 1)[0] if ":" in short else ""


def _ns_name(namespace, name):
    return "%s:%s" % (namespace, name) if namespace else name


def _is_under(path, roots):
    for r in roots:
        if path == r or path.startswith(r + "|"):
            return True
    return False


def is_temporary(path):
    """True for nodes inside the exporter's sequence group (haxSequenceExport_GRP*)."""
    first = path.lstrip("|").split("|")[0] if path else ""
    return first.split(":")[-1].startswith(SEQUENCE_TEMP_GROUP)


CONTROL_JOINT_ATTR = "fo4ControlJoint"   # rig 2.1.0 (planned): controls of node type joint carry this tag


def control_set_members():
    """Long names of the members of each FO4 rig's own control set: AdvancedSkeleton's ControlSet in the namespace of a
    fo4RigInfo node. A set of another name (or in a namespace without a rig) is never a control set: a user's
    "MyControlSet" holding a bone must not hide that bone (audit A11, defect 2)."""
    out = set()
    for info in cmds.ls(RIG_INFO, recursive=True) or []:      # any namespace depth (audit A12 N4)
        s = _ns_name(namespace_of(info), "ControlSet")
        if cmds.objExists(s) and cmds.nodeType(s) == "objectSet":
            out.update(cmds.ls(cmds.sets(s, q=True) or [], long=True) or [])
    return out


def control_joint_reason(node, members=None):
    """Why a node is a rig control and not a skeleton joint ("tagged fo4ControlJoint", "in the rig's ControlSet"), or None."""
    try:
        if cmds.attributeQuery(CONTROL_JOINT_ATTR, node=node, exists=True):
            return "tagged %s" % CONTROL_JOINT_ATTR
    except Exception:
        return None
    if members is None:
        members = control_set_members()
    return "in the rig's ControlSet" if (cmds.ls(node, long=True) or [node])[0] in members else None


def is_control_joint(node, members=None):
    """True for a rig control that happens to be a joint (rig 2.1.0 IK controls): never a skeleton joint."""
    return control_joint_reason(node, members) is not None


def control_joint_names(members=None):
    """Long names of every node that is a rig control by is_control_joint's rule: tagged fo4ControlJoint (one scene query,
    all namespaces) or in a rig's ControlSet."""
    members = control_set_members() if members is None else members
    tagged = cmds.ls("*." + CONTROL_JOINT_ATTR, recursive=True, objectsOnly=True, long=True) or []
    return set(tagged) | set(members)


def skeleton_joints(joints, members=None):
    """The joints of a list that are not rig controls (see is_control_joint). members: the control set, read once by the
    caller when it filters several lists. Two scene queries per call whatever the list's length (audit A11, item 7: it
    asked every joint on its own)."""
    controls = control_joint_names(members)
    if not controls:
        return list(joints)
    leaves = set(c.rsplit("|", 1)[-1] for c in controls)
    out = []
    for j in joints:
        if j.rsplit("|", 1)[-1] not in leaves:
            out.append(j)       # no control has this leaf name: nothing to ask the scene
            continue
        full = j if j.startswith("|") else ((cmds.ls(j, long=True) or [j])[0])
        if full not in controls:
            out.append(j)
    return out


class ControlJointConflict(RuntimeError):
    """A node carries a game bone's identity and is marked as a rig control at the same time."""


def _check_bone_controls(candidates, source, members, kept_indices=None):
    """Refuse a contradiction: a candidate that carries a game bone identity (named by the export set or fo4RigInfo, or
    the only joint for its bone index) and is marked as a control. Returns the candidates that are not controls."""
    out = []
    for j in candidates:
        why = control_joint_reason(j, members)
        if why is None:
            out.append(j)
            continue
        named = source and not source.startswith("joints with")
        sole = kept_indices is not None and _index_of(j) >= 0 and _index_of(j) not in kept_indices
        if named or sole:
            raise ControlJointConflict(
                "Refusing to write: %s carries the game bone %s (%s) and is also a rig control (%s). A bone that is a control "
                "would be left out of the clip. Remove the tag or take it out of the control set, or take it out of the export "
                "set." % (j, cmds.getAttr(j + "." + HKX_NAME_ATTR) if cmds.attributeQuery(HKX_NAME_ATTR, node=j, exists=True)
                          else _index_of(j), source if named else "the only joint with its %s" % INDEX_ATTR, why))
    return out


def _index_of(joint):
    try:
        if cmds.attributeQuery(INDEX_ATTR, node=joint, exists=True):
            return int(cmds.getAttr(joint + "." + INDEX_ATTR))
    except Exception:
        pass
    return -1


def rig_info_for(namespace):
    """The fo4RigInfo node of the character in this namespace, or None. Never another character's."""
    name = _ns_name(namespace or "", RIG_INFO)
    found = cmds.ls(name) or []
    return found[0] if len(found) == 1 else None


def rig_namespaces():
    """Namespaces that hold a game Root joint (fo4HkxIndex 0) outside the exporter's temporary group."""
    out = set()
    for j in skeleton_joints(cmds.ls(type="joint", long=True) or []):
        if not is_temporary(j) and _index_of(j) == 0:
            out.add(namespace_of(j))
    return sorted(out)


def _candidates_from_set(namespace):
    """Joints of the export set. With namespace None, the union over every character's set,
    so that two characters are both seen and the caller has to choose."""
    names = [_ns_name(namespace, EXPORT_SET)] if namespace is not None else cmds.ls(EXPORT_SET, recursive=True, type="objectSet")
    joints, used = [], []
    for name in names:
        if cmds.objExists(name) and cmds.nodeType(name) == "objectSet":
            members = cmds.ls(cmds.sets(name, q=True) or [], type="joint", long=True) or []
            if members:
                joints += [j for j in members if j not in joints]
                used.append(name)
    return joints, ("set %s" % ", ".join(used)) if used else ""


def _candidates_from_rig_info(namespace):
    names = [_ns_name(namespace, RIG_INFO)] if namespace is not None else cmds.ls(RIG_INFO, recursive=True)
    if namespace is None and len(names) > 1:
        out, used = [], []
        for name in names:
            joints, src = _candidates_from_rig_info(namespace_of(name))
            if joints:
                out += joints
                used.append(src)
        return out, "; ".join(used)
    for name in names:
        if not cmds.objExists(name):
            continue
        ns = namespace_of(name)
        # fo4RigInfo.exportSet names the object set, fo4RigInfo.exportJoints[i] names the joint of bone i.
        if cmds.attributeQuery("exportSet", node=name, exists=True):
            set_name = cmds.getAttr(name + ".exportSet") or ""
            cand = _ns_name(ns, set_name) if set_name else ""
            if cand and cmds.objExists(cand) and cmds.nodeType(cand) == "objectSet":
                joints = cmds.ls(cmds.sets(cand, q=True) or [], type="joint", long=True) or []
                if joints:
                    return joints, "%s.exportSet" % name
        if cmds.attributeQuery("exportJoints", node=name, exists=True):
            joints = []
            for i in cmds.getAttr(name + ".exportJoints", multiIndices=True) or []:
                value = cmds.getAttr("%s.exportJoints[%d]" % (name, i)) or ""
                found = cmds.ls(_ns_name(ns, value), type="joint", long=True) or []
                if len(found) == 1:
                    joints.append(found[0])
            if joints:
                return joints, "%s.exportJoints" % name
    return [], ""


def find_game_space(namespace="", root_joint=None):
    """The node whose space is game space for the character in this namespace, or None.

    Order: the character's fo4RigInfo.gameSpace connection, then a node named
    <namespace>:fo4_game_space. Nodes of other characters are never returned, and there is
    no fallback to an arbitrary parent: the sampler refuses to measure Root against
    something that is not the game space (root_joint is accepted for older callers).
    """
    namespace = namespace or ""
    info = rig_info_for(namespace)
    if info and cmds.attributeQuery("gameSpace", node=info, exists=True):
        conn = cmds.listConnections(info + ".gameSpace", source=True, destination=False) or []
        if conn:
            return cmds.ls(conn[0], long=True)[0]
    found = [n for n in (cmds.ls(_ns_name(namespace, GAME_SPACE), long=True) or []) if not is_temporary(n)]
    if len(found) == 1:
        return found[0]
    return None


def find_game_skeleton(namespace=None, under=None, kind="auto", exclude=None, strict_namespace=False):
    """Locate the game joints of one character.

    namespace  None means "work it out"; "" means the root namespace.
    under      optional list of nodes. Only joints at or below them count when one of them
               holds the Root joint; otherwise they only pick the namespace.
    kind       "auto", "3rd" or "1st" (the view), or a full skeleton_data kind. The family, human or power
               armor, always comes from the joints (joint_family), so "1st" on the power armor rig gives
               "pa1st". Auto says third person when the family's CamTarget joint exists.
    exclude    optional list of nodes whose subtrees are never used (the exporter's
               temporary duplicates). The sequence group is always excluded.
    strict_namespace  raise when the given namespace holds no game joints, instead of
               falling back to the only character in the scene.
    """
    under_long = [u for u in (cmds.ls(under, long=True) if under else []) if not is_temporary(u)]
    exclude_long = cmds.ls(exclude, long=True) if exclude else []
    tagged = []
    source = ""
    if not under_long:
        tagged, source = _candidates_from_set(namespace)
        if not tagged:
            tagged, source = _candidates_from_rig_info(namespace)
    if not tagged:
        tagged = [j for j in (cmds.ls(type="joint", long=True) or [])
                  if cmds.attributeQuery(INDEX_ATTR, node=j, exists=True)]
        source = "joints with %s" % INDEX_ATTR
    tagged = [j for j in tagged if not is_temporary(j) and not _is_under(j, exclude_long)]
    # Rig controls that are joints (rig 2.1.0) are never bones; a node that is both is refused, never silently dropped.
    members = control_set_members()
    kept = set(_index_of(j) for j in tagged if not is_control_joint(j, members)) if source.startswith("joints with") else None
    tagged = _check_bone_controls(tagged, source, members, kept)
    if under_long:
        # The export roots only pick between copies of the skeleton. They never trim the bone
        # list: a copy counts only when its Root bone is inside, and a partial clip is a
        # setting, not a selection.
        inside = [j for j in tagged if _is_under(j, under_long)]
        if any(_index_of(j) == 0 for j in inside):
            tagged = inside
            source += " under %s" % ", ".join(u.split("|")[-1] for u in under_long)
        elif inside:
            wanted_ns = set(namespace_of(j) for j in inside)
            tagged = [j for j in tagged if namespace_of(j) in wanted_ns]
    indexed = [(j, _index_of(j)) for j in tagged]
    indexed = [(j, i) for j, i in indexed if i >= 0]
    if not indexed:
        raise RuntimeError("No Fallout 4 game joints found. The joints need the %s attribute "
                           "that the FO4 base scene and rig carry." % INDEX_ATTR)
    by_ns = {}
    for j, i in indexed:
        by_ns.setdefault(namespace_of(j), []).append((j, i))
    if namespace is not None and namespace in by_ns:
        chosen = namespace
    elif namespace is not None and strict_namespace:
        raise RuntimeError("No Fallout 4 game joints in namespace %r. Characters in the scene: %s."
                           % (namespace, ", ".join(repr(n) for n in sorted(by_ns))))
    elif len(by_ns) == 1:
        chosen = list(by_ns)[0]
    else:
        sel_ns = [namespace_of(s) for s in (cmds.ls(selection=True, long=True) or [])]
        hits = [n for n in sel_ns if n in by_ns]
        if hits:
            chosen = hits[0]
        else:
            raise RuntimeError("Game joints exist in %d namespaces (%s). Pick one in the exporter's "
                               "Namespace menu or select a joint of the character."
                               % (len(by_ns), ", ".join(repr(n) for n in sorted(by_ns))))
    out = GameSkeleton()
    out.namespace = chosen
    out.source = source
    out.rig_info = rig_info_for(chosen)
    dupes = []
    for j, i in by_ns[chosen]:
        if i in out.joints:
            dupes.append(i)
            continue
        out.joints[i] = j
        name = ""
        if cmds.attributeQuery(HKX_NAME_ATTR, node=j, exists=True):
            name = cmds.getAttr(j + "." + HKX_NAME_ATTR) or ""
        out.names[i] = name
    if dupes:
        raise RuntimeError("More than one joint claims HKX bone index %s in namespace %r. Limit the "
                           "search with the export root or delete the stale copy." % (sorted(set(dupes))[:5], chosen))
    out.family = joint_family(out.names)
    if out.family == "pa":
        # The power armor rig's joints carry the third person armor numbering (110 bones, CamTarget last).
        if kind == "auto":
            kind = "pa3rd" if PA_CAMTARGET_INDEX in out.joints else "pa1st"
        kind = skeleton_data.kind_for("pa", kind)
        if kind == "pa1st":
            # First person: the 94 bone list of the game's first person skeleton. Bones 0 to 91 are the same bones
            # under the same indices; the armor bones and CamTarget are not in it, and its two rib helpers have no
            # joint on this rig (the sampler writes them at their reference pose).
            for i in [i for i in out.joints if i >= skeleton_data.SHARED_BONES]:
                out.joints.pop(i, None)
                out.names.pop(i, None)
    else:
        if kind == "auto":
            kind = "3rd" if 94 in out.joints else "1st"
        kind = skeleton_data.kind_for("human", kind)
        if kind == "1st":
            out.joints.pop(94, None)
            out.names.pop(94, None)
    out.kind = kind
    out.game_space = find_game_space(chosen)
    return out


PA_CAMTARGET_INDEX = 109    # CamTarget in the power armor third person skeleton (94 in the human one)


def joint_family(names):
    """"pa" when the joints' HKX bone names past index 91 are the power armor skeleton's (index 92 is Back_Armor
    there and L_RibHelper on the human skeletons), else "human". names: {bone index: fo4HkxBoneName}."""
    pa = skeleton_data.get("pa3rd")
    hits = sum(1 for i, n in names.items() if i >= skeleton_data.SHARED_BONES and i < len(pa) and n and n.lower() == pa.bones[i].lower())
    past = sum(1 for i in names if i >= skeleton_data.SHARED_BONES)
    return "pa" if hits and hits * 2 > past else "human"


def rig_info_joint_mismatches(gs):
    """Bones whose joint differs from the one the character's fo4RigInfo.exportJoints names.

    An independent check that the sampler reads the character's own live joints: the rig
    info node is not part of the joint hierarchy, so no exporter duplicate copies it.
    Returns [(bone index, sampled joint, rig info joint)]; empty without a rig info node.
    """
    info = gs.rig_info
    if not info or not cmds.attributeQuery("exportJoints", node=info, exists=True):
        return []
    out = []
    ns = namespace_of(info)
    for i in cmds.getAttr(info + ".exportJoints", multiIndices=True) or []:
        value = cmds.getAttr("%s.exportJoints[%d]" % (info, i)) or ""
        if not value or i not in gs.joints:
            continue
        found = cmds.ls(_ns_name(ns, value), type="joint", long=True) or []
        if len(found) == 1 and found[0] != gs.joints[i]:
            out.append((i, gs.joints[i], found[0]))
    return out


def is_translation_locked(joint):
    """True when the joint has fo4AllowTranslate and it is off (the rig drives it in rotation only)."""
    try:
        return (cmds.attributeQuery(ALLOW_TRANSLATE_ATTR, node=joint, exists=True)
                and not cmds.getAttr(joint + "." + ALLOW_TRANSLATE_ATTR))
    except Exception:
        return False


def locked_translation(joint, skeleton=None, index=None, source="hkx_reference"):
    """Exact local translation (x, y, z) of a joint whose fo4AllowTranslate is off, else None.

    The rig drives such bones in rotation only: in game animation they never translate, so
    their local translation is a constant by definition and is written exactly.

    source "hkx_reference" (with skeleton and index): the reference pose of the vanilla
        skeleton.hkx, the value the game itself falls back to for a bone a clip leaves out.
    source "nif_rest", or no skeleton given: fo4RestLocalMatrix, the NIF rest pose the base
        scene was built from. The two agree within 0.0008 units except the right hand
        fingers 21, 31, 41 and 51 (0.0011 to 0.0013). Vanilla clips scatter by up to about
        0.0006 around a value between them, so neither is what Bethesda's clips hold exactly.
    """
    try:
        if not is_translation_locked(joint):
            return None
        if skeleton is not None and index is not None and source != "nif_rest":
            return tuple(skeleton.reference_pose[index][0])
        if cmds.attributeQuery(REST_MATRIX_ATTR, node=joint, exists=True):
            m = cmds.getAttr(joint + "." + REST_MATRIX_ATTR)
            return (m[12], m[13], m[14])
    except Exception:
        pass
    return None


def bone_names_for(game_skeleton):
    """HKX bone names in index order for the detected rig kind."""
    return list(skeleton_data.get(game_skeleton.kind).bones)


# One implementation: scene.dg_evaluation is evalguard.dg_evaluation (DG with cached playback off,
# every plug marked dirty after leaving the evaluation manager, all put back afterwards).
from .evalguard import dg_evaluation  # noqa: E402,F401
