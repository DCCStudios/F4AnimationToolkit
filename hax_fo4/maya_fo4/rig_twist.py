"""Twist ring math for the FO4 rig, used by the importer's twist "bake" mode.

Vendored from the rig lane's tools/fo4_rig_tools.py (twist_ring_info, twist_swing, bone_twist,
unwrap, build of 2026-11-14 19:18), because the installed tools cannot depend on the project's
tools folder. The one change: joints are looked up inside a namespace.

A ring turns its game twist bone about the bone axis. The value that reproduces a clip's
twist bone, with the automatic twist off and the ring's rotateX at 0, is the twist part of
the bone's rotation against its base bone, measured from rest. The swing part is what a
ring cannot reproduce.
"""
import math

import maya.api.OpenMaya as om
import maya.cmds as cmds

REST_ATTR = "fo4RestLocalMatrix"

# Ring -> (twist bone, base bone, bone whose rest position in the base bone's space gives
# the twist axis). Names without the side letter.
TWIST = {
    "TwistForeArm2": ("Arm_ForeArm2", "Arm_ForeArm1", "Arm_ForeArm2"),
    "TwistForeArm3": ("Arm_ForeArm3", "Arm_ForeArm1", "Arm_ForeArm2"),
    "TwistUpperArm1": ("Arm_UpperTwist1", "Arm_UpperArm", "Arm_ForeArm1"),
    "TwistUpperArm2": ("Arm_UpperTwist2", "Arm_UpperArm", "Arm_ForeArm1"),
}


def _joint(namespace, name):
    for cand in (("%s:%s" % (namespace, name)) if namespace else name, name):
        found = cmds.ls(cand, type="joint", long=True) or []
        if len(found) == 1:
            return found[0]
    return None


def _rest(joint):
    return om.MMatrix(cmds.getAttr("%s.%s" % (joint, REST_ATTR)))


AXIS_MIN_LENGTH = 1e-3
# Where the table's axis bone sits on the base bone (no direction): the bone at the far end of the segment.
FALLBACK_AXIS_BONE = {"TwistForeArm2": "Arm_Hand", "TwistForeArm3": "Arm_Hand"}


def _position_in(joint, base):
    """Rest position of a joint in the space of a joint above it (rest local matrices multiplied up the scene
    hierarchy), or None when base is not above it or a joint on the way has no rest matrix."""
    if not joint:
        return None
    m = om.MMatrix()
    j = joint
    while j != base:
        if not cmds.attributeQuery(REST_ATTR, node=j, exists=True):
            return None
        m = m * _rest(j)
        parent = cmds.listRelatives(j, parent=True, fullPath=True)
        if not parent:
            return None
        j = parent[0]
    return om.MTransformationMatrix(m).translation(om.MSpace.kTransform)


def rotation_part(m):
    return om.MTransformationMatrix(m).asRotateMatrix()


def ring_info(ring, namespace=""):
    """For a ring such as "TwistForeArm3_L": a dict with the bone names from the twist bone up to
    (not including) the base bone, the base bone, the unit twist axis in the base bone's space
    and the rest rotation of the twist bone relative to the base bone. None when the ring or
    its joints are not what this rig build describes."""
    bare = ring.split("|")[-1].split(":")[-1]
    key, side = bare[:-2], bare[-1]
    if key not in TWIST or side not in "LR":
        return None
    bone, base, axis_bone = (side + n for n in TWIST[key])
    joints = dict((n, _joint(namespace, n)) for n in (bone, base, axis_bone))
    if None in joints.values():
        return None
    for j in joints.values():
        if not cmds.attributeQuery(REST_ATTR, node=j, exists=True):
            return None
    t = om.MTransformationMatrix(_rest(joints[axis_bone])).translation(om.MSpace.kTransform)
    if om.MVector(t).length() < AXIS_MIN_LENGTH:
        # The power armor skeleton has ForeArm2 at the elbow itself (rest translation zero), so it gives no direction.
        # The ring turns about the line from the base bone to the hand there (fo4RigInfo.twist, "axis").
        t = _position_in(_joint(namespace, side + FALLBACK_AXIS_BONE.get(key, "")), joints[base])
        if t is None or om.MVector(t).length() < AXIS_MIN_LENGTH:
            return None
    rel = om.MMatrix()
    chain = []
    j = joints[bone]
    while j != joints[base]:
        chain.append(j.split("|")[-1].split(":")[-1])
        rel = rel * _rest(j)
        parent = cmds.listRelatives(j, parent=True, fullPath=True)
        if not parent:
            return None
        j = parent[0]
    return {"bone": bone, "base": base, "chain": chain, "axis": om.MVector(t).normal(), "rest": rotation_part(rel)}


def twist_swing(delta, axis):
    """Swing-twist split of a rotation matrix: (twist about axis, swing) in degrees."""
    q = om.MTransformationMatrix(delta).rotation(asQuaternion=True)
    p = q.x * axis.x + q.y * axis.y + q.z * axis.z
    tw = 2.0 * math.atan2(p, q.w)
    half = tw / 2.0
    tq = om.MQuaternion(axis.x * math.sin(half), axis.y * math.sin(half), axis.z * math.sin(half), math.cos(half))
    sw = q * tq.inverse()
    deg = math.degrees(tw)
    deg = deg - 360.0 if deg > 180.0 else deg + 360.0 if deg <= -180.0 else deg
    return deg, math.degrees(2.0 * math.acos(min(1.0, abs(sw.w))))


def twist_from_relative(info, relative):
    """(twist, swing) in degrees for the twist bone's matrix relative to its base bone."""
    return twist_swing(info["rest"].inverse() * rotation_part(relative), info["axis"])


def unwrap(angles):
    """Remove 360 degree jumps from a list of angles sampled over time."""
    out = []
    for a in angles:
        if out:
            while a - out[-1] > 180.0:
                a -= 360.0
            while a - out[-1] < -180.0:
                a += 360.0
        out.append(a)
    return out
