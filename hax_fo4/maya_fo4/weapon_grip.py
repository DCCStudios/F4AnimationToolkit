"""Which hands grip the weapon in a clip, measured on the clip's own game joints (no Maya needed).

A hand counts as gripping when its transform relative to the Weapon bone stays the same through the clip: the hand's
position in the Weapon bone's frame moves no more than GRIP_POSITION_TOLERANCE units from its median, and its rotation
in that frame turns no more than GRIP_ROTATION_TOLERANCE degrees from its first frame, on every frame. Used by the HKX
importer's "Hands in IK follow the weapon" option ("Hands that grip the weapon").

    from maya_fo4 import weapon_grip
    weapon_grip.measure(clip, skel)   # {"animates_weapon": bool, "hands": {"R": {...}, "L": {...}}, "gripping": ["R"]}
"""
from . import qsmath as qm

WEAPON_BONE = "Weapon"
HAND_BONES = {"R": "RArm_Hand", "L": "LArm_Hand"}
GRIP_POSITION_TOLERANCE = 1.0       # units (about 1.4 cm): the hand slides no further than this along the weapon
GRIP_ROTATION_TOLERANCE = 10.0      # degrees: the hand turns no further than this against the weapon
WEAPON_MOVE_TOLERANCE = 0.01        # units / degrees: a Weapon track that moves less than this does not animate it


def _full_rows(clip, skel):
    track_of = {b: t for t, b in enumerate(clip["bone_indices"])}
    return [[row[track_of[i]] if i in track_of else skel.reference_pose[i] for i in range(len(skel.bones))]
            for row in clip["frames"]]


def animates_weapon(clip, skel):
    """True when the clip has a Weapon track that moves away from the reference pose on some frame."""
    if WEAPON_BONE not in skel.bones:
        return False
    w = skel.bones.index(WEAPON_BONE)
    for t, b in enumerate(clip.get("bone_indices") or []):
        if b != w:
            continue
        T0, R0, _S = skel.reference_pose[b]
        for row in clip["frames"]:
            if qm.v_len(qm.v_sub(tuple(row[t][0]), tuple(T0))) > WEAPON_MOVE_TOLERANCE or \
                    qm.q_angle_deg(tuple(row[t][1]), tuple(R0)) > WEAPON_MOVE_TOLERANCE:
                return True
    return False


def measure(clip, skel, pos_tol=GRIP_POSITION_TOLERANCE, rot_tol=GRIP_ROTATION_TOLERANCE):
    """Per hand: the largest drift of the hand against the Weapon bone over the clip (units and degrees) and whether it
    grips (both within the tolerances). gripping lists the hands that do ("R", "L"), right first."""
    out = {"animates_weapon": animates_weapon(clip, skel), "hands": {}, "gripping": [],
           "tolerance": {"units": pos_tol, "degrees": rot_tol}}
    if WEAPON_BONE not in skel.bones:
        return out
    w = skel.bones.index(WEAPON_BONE)
    rows = _full_rows(clip, skel)
    rel = {h: [] for h in HAND_BONES}
    for row in rows:
        world = qm.world_transforms(row, skel.parents)
        pw, qw = world[w][0], world[w][1]
        inv = qm.q_conj(qw)
        for h, bone in HAND_BONES.items():
            if bone not in skel.bones:
                continue
            ph, qh = world[skel.bones.index(bone)][0], world[skel.bones.index(bone)][1]
            rel[h].append((qm.q_rotate(inv, qm.v_sub(ph, pw)), qm.q_mul(inv, qh)))
    for h, seq in rel.items():
        if not seq:
            continue
        mid = tuple(sorted(p[0][k] for p in seq)[len(seq) // 2] for k in range(3))
        drift_t = max(qm.v_len(qm.v_sub(p[0], mid)) for p in seq)
        drift_r = max(qm.q_angle_deg(p[1], seq[0][1]) for p in seq)
        grips = drift_t <= pos_tol and drift_r <= rot_tol
        out["hands"][h] = {"bone": HAND_BONES[h], "drift_units": round(drift_t, 3), "drift_degrees": round(drift_r, 2),
                           "grips": grips}
        if grips:
            out["gripping"].append(h)
    return out


def describe(m):
    """One line for the import summary."""
    parts = []
    for h, name in (("R", "right"), ("L", "left")):
        d = m["hands"].get(h)
        if d:
            parts.append("%s hand %s (drift %.2f units, %.1f degrees)" % (name, "grips" if d["grips"] else "does not grip",
                                                                         d["drift_units"], d["drift_degrees"]))
    return ("Hands that grip the weapon, measured on the clip against the Weapon bone (tolerance %.1f units, %.0f degrees): %s."
            % (m["tolerance"]["units"], m["tolerance"]["degrees"], "; ".join(parts) or "no hand bones"))
