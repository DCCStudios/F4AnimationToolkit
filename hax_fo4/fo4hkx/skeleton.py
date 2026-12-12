"""hkaSkeleton: read skeletons from a packfile and write a skeleton file.

``build_skeleton_file`` is the output half of HCT's Create Skeletons filter. The vanilla first
person skeleton rebuilt from the model alone is byte identical to Bethesda's file.
"""
from .errors import HkxError
from .model import DEFAULT_CONTAINER_NAME, Skeleton
from .objects import (AnimationContainer, HkxFile, NamedVariant, RootLevelContainer,
                      SkeletonObject, load_file, read_file, write_file)


def skeleton_from_object(obj):
    pose = [(tuple(p[0:3]), tuple(p[4:8]), tuple(p[8:11])) for p in obj.reference_pose]
    return Skeleton(name=obj.name, bones=list(obj.bones), parents=list(obj.parents), reference_pose=pose,
                    lock_translation=[bool(x) for x in obj.lock_translation], float_slots=list(obj.float_slots),
                    reference_floats=list(obj.reference_floats), partitions=list(obj.partitions),
                    reference_pose_w=[(p[3], p[11]) for p in obj.reference_pose])


def skeleton_to_object(sk):
    sk.validate()
    obj = SkeletonObject()
    obj.name = sk.name
    obj.bones = list(sk.bones)
    obj.parents = list(sk.parents)
    locks = list(sk.lock_translation) or [False] * len(sk.bones)
    obj.lock_translation = [1 if x else 0 for x in locks]
    w = sk.reference_pose_w or [(0.0, 0.0)] * len(sk.bones)
    obj.reference_pose = [tuple(T) + (w[i][0],) + tuple(R) + tuple(S) + (w[i][1],)
                          for i, (T, R, S) in enumerate(sk.reference_pose)]
    obj.reference_floats = list(sk.reference_floats)
    obj.float_slots = list(sk.float_slots)
    obj.partitions = list(sk.partitions)
    return obj


def skeletons_from_file(hkx):
    """Every hkaSkeleton in a parsed file, in file order."""
    return [skeleton_from_object(o) for o in hkx.find(SkeletonObject)]


def load_skeleton(path_or_bytes, index=0):
    """Read one skeleton. index 0 is the animation skeleton; the vanilla third person file
    also holds the 18-bone ragdoll skeleton at index 1."""
    hkx = read_file(path_or_bytes) if isinstance(path_or_bytes, (bytes, bytearray)) else load_file(path_or_bytes)
    found = skeletons_from_file(hkx)
    if not found:
        raise HkxError("%s holds no hkaSkeleton" % (hkx.path or "the data"))
    if index >= len(found):
        raise HkxError("%s holds %d skeletons, index %d does not exist" % (hkx.path or "the data", len(found), index))
    return found[index]


def build_skeleton_file(skeletons, container_name=DEFAULT_CONTAINER_NAME):
    """Packfile bytes holding the given skeleton or skeletons and nothing else."""
    if isinstance(skeletons, Skeleton):
        skeletons = [skeletons]
    hkx = HkxFile()
    cont = AnimationContainer()
    cont.skeletons = [skeleton_to_object(s) for s in skeletons]
    hkx.objects = [RootLevelContainer([NamedVariant(container_name, "hkaAnimationContainer", cont)]), cont] + cont.skeletons
    return write_file(hkx)
