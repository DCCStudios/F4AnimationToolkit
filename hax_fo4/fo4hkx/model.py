"""Plain data classes: what a clip and a skeleton mean, without any file layout.

A transform is ``(T, R, S)``: translation (x, y, z), rotation quaternion (x, y, z, w) and
scale (x, y, z), all Python floats, local to the parent bone.
"""
from dataclasses import dataclass, field

from .mathutil import IDENTITY

NORMAL, ADDITIVE_DEPRECATED, ADDITIVE = 0, 1, 2
DEFAULT_CONTAINER_NAME = "Merged Animation Container"
HCT_CONTAINER_NAME = "Animation Container"


@dataclass
class Annotation:
    time: float          # seconds from the clip start
    text: str


@dataclass
class RootMotion:
    """hkaDefaultAnimatedReferenceFrame. Each sample is (x, y, z, yaw): translation in game
    units from the clip start and rotation about ``up`` in radians."""
    samples: list
    up: tuple = (0.0, 0.0, 1.0, 0.0)
    forward: tuple = (0.0, 1.0, 0.0, 0.0)
    duration: float = None       # None: use the clip duration
    frame_type: int = 0


@dataclass
class Skeleton:
    name: str = "Root"
    bones: list = field(default_factory=list)
    parents: list = field(default_factory=list)            # -1 for a root
    reference_pose: list = field(default_factory=list)     # (T, R, S) per bone
    lock_translation: list = field(default_factory=list)
    float_slots: list = field(default_factory=list)
    reference_floats: list = field(default_factory=list)
    partitions: list = field(default_factory=list)         # (name, start bone, bone count)
    # The unused fourth float of each stored translation and scale. Vanilla files hold
    # leftovers there; they are kept so a skeleton rewrites byte for byte.
    reference_pose_w: list = None

    def index(self, bone):
        if isinstance(bone, int):
            return bone
        try:
            return self.bones.index(bone)
        except ValueError:
            raise KeyError("skeleton %r has no bone named %r" % (self.name, bone)) from None

    def validate(self):
        n = len(self.bones)
        if not (len(self.parents) == n == len(self.reference_pose)):
            raise ValueError("skeleton arrays have different lengths")
        for i, p in enumerate(self.parents):
            if not -1 <= p < i:
                raise ValueError("bone %d (%s) has parent %d; parents must come first" % (i, self.bones[i], p))


@dataclass
class Animation:
    """Uncompressed clip: frames[f][track] = (T, R, S).

    track_to_bone maps each track to a skeleton bone. annotations and track_names hold one
    entry per track. duration is (frames - 1) / fps unless set (2-frame pose clips in vanilla
    have arbitrary durations)."""
    frames: list
    fps: float = 30.0
    track_to_bone: list = None
    float_frames: list = None            # float_frames[f][float track]
    float_to_slot: list = None
    annotations: list = None
    track_names: list = None
    blend_hint: int = NORMAL
    root_motion: RootMotion = None
    skeleton_name: str = "Root"
    partition_indices: list = field(default_factory=list)
    duration: float = None
    source_class: str = ""

    def __post_init__(self):
        n = self.num_tracks
        if self.track_to_bone is None:
            self.track_to_bone = list(range(n))
        if self.annotations is None:
            self.annotations = [[] for _ in range(n)]
        if self.track_names is None:
            self.track_names = [""] * n
        if self.duration is None:
            self.duration = (self.num_frames - 1) / self.fps if self.num_frames > 1 else 0.0
        nf = self.num_float_tracks
        if self.float_to_slot is None:
            self.float_to_slot = list(range(nf))

    @property
    def num_frames(self):
        return len(self.frames)

    @property
    def num_tracks(self):
        return len(self.frames[0]) if self.frames else 0

    @property
    def num_float_tracks(self):
        return len(self.float_frames[0]) if self.float_frames else 0

    @property
    def is_identity_binding(self):
        return list(self.track_to_bone) == list(range(self.num_tracks))

    def all_annotations(self):
        """Every annotation as (track, Annotation), sorted by time."""
        out = [(t, a) for t, lst in enumerate(self.annotations) for a in lst]
        out.sort(key=lambda x: x[1].time)
        return out

    def copy(self, **changes):
        import copy
        new = copy.copy(self)
        new.frames = [list(r) for r in self.frames]
        new.float_frames = [list(r) for r in self.float_frames] if self.float_frames else None
        new.track_to_bone = list(self.track_to_bone)
        new.float_to_slot = list(self.float_to_slot)
        new.annotations = [[Annotation(a.time, a.text) for a in lst] for lst in self.annotations]
        new.track_names = list(self.track_names)
        new.partition_indices = list(self.partition_indices)
        if self.root_motion is not None:
            new.root_motion = RootMotion(list(self.root_motion.samples), self.root_motion.up, self.root_motion.forward,
                                         self.root_motion.duration, self.root_motion.frame_type)
        for k, v in changes.items():
            setattr(new, k, v)
        return new

    def track_of_bone(self, bone_index):
        try:
            return self.track_to_bone.index(bone_index)
        except ValueError:
            return None


@dataclass
class Clip:
    """One animation plus what surrounds it in the file.

    resource_data: write the empty "Resource Data" container most vanilla clips carry.
    sync_offset: 16 floats of the "SyncAnimOffset" hkSimpleLocalFrame of a paired clip, as
        stored (three rotation columns then translation, four floats each, fourth floats 0).
        Build it with api.sync_offset_from_matrix.
    prune_identity_binding: write an empty track-to-bone array when the binding is the
        identity, as the HCT presets do. Vanilla files keep the identity list.
    extra_variants: (name, class name, opaque object) entries read from a file and written
        back unchanged.
    """
    animation: Animation
    container_name: str = DEFAULT_CONTAINER_NAME
    resource_data: bool = True
    resource_data_name: str = "Resource Data"
    sync_offset: tuple = None
    sync_offset_name: str = "SyncAnimOffset"
    prune_identity_binding: bool = False
    extra_variants: list = field(default_factory=list)
    # "clamp": move annotation times into [0, duration], as HCT's Create Animations does.
    # "keep": write times as given (the Blender pipeline lets an event sit one frame past the end).
    # "error": refuse a time outside the clip. A clip read from a file has "keep".
    annotation_times: str = "clamp"
    # Write annotations in list order instead of sorting by time. Set for clips read from a
    # file, because a few vanilla clips store track 0 out of time order.
    keep_annotation_order: bool = False


@dataclass
class SceneNode:
    """A node of the exported scene, as HCT's hkxNode: one local transform per frame."""
    name: str
    parent: str = None                    # None: child of the scene root
    keyframes: list = field(default_factory=lambda: [IDENTITY])
    annotations: list = field(default_factory=list)


@dataclass
class Scene:
    """What the modeler exporter hands to the filter pipeline: nodes sampled once per frame."""
    nodes: list = field(default_factory=list)
    fps: float = 30.0
    float_channels: dict = field(default_factory=dict)    # name -> one value per frame

    def node(self, name):
        for n in self.nodes:
            if n.name == name:
                return n
        raise KeyError("scene has no node named %r" % name)

    def has(self, name):
        return any(n.name == name for n in self.nodes)

    @property
    def num_frames(self):
        return max((len(n.keyframes) for n in self.nodes), default=0)

    @property
    def length(self):
        """Scene length in seconds: (frames - 1) / fps, both end frames included."""
        return (self.num_frames - 1) / self.fps if self.num_frames > 1 else 0.0

    def copy(self):
        return Scene([SceneNode(n.name, n.parent, list(n.keyframes), [Annotation(a.time, a.text) for a in n.annotations])
                      for n in self.nodes], self.fps, {k: list(v) for k, v in self.float_channels.items()})

    def key(self, node, frame):
        """Local transform of a node at a frame. A node with fewer keys holds its last one."""
        k = node.keyframes
        return k[frame] if frame < len(k) else k[-1]

    @classmethod
    def from_frames(cls, frames, skeleton, fps=30.0, annotations=None, annotation_bone=0):
        """Wrap per-bone local transforms (frames[f][bone]) as a scene with the skeleton's hierarchy."""
        nodes = []
        for i, name in enumerate(skeleton.bones):
            p = skeleton.parents[i]
            nodes.append(SceneNode(name, skeleton.bones[p] if p >= 0 else None, [row[i] for row in frames]))
        if annotations:
            nodes[skeleton.index(annotation_bone)].annotations = list(annotations)
        return cls(nodes, fps)
