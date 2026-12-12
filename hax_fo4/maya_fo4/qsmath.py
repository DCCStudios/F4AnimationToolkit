"""Quaternion and TRS math for the Fallout 4 tools. Pure Python, no Maya.

Conventions:
  - A quaternion is (x, y, z, w), the order an HKX track stores.
  - A transform is a tuple (T, R, S): translation xyz, rotation quaternion, scale xyz.
  - Column vector convention, as in Havok: a child's world transform is
    parent * child, and qs_mul(a, b) applies b first, then a.
  - Scale is treated as Havok's hkQsTransform treats it: component wise, no shear.
"""
import math

IDENTITY_Q = (0.0, 0.0, 0.0, 1.0)
IDENTITY = ((0.0, 0.0, 0.0), IDENTITY_Q, (1.0, 1.0, 1.0))


def q_mul(a, b):
    """Hamilton product a * b. Rotating by the result applies b first, then a."""
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz)


def q_conj(q):
    return (-q[0], -q[1], -q[2], q[3])


def q_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3]


def q_normalize(q):
    n = math.sqrt(q_dot(q, q))
    if n == 0.0:
        return IDENTITY_Q
    return (q[0] / n, q[1] / n, q[2] / n, q[3] / n)


def q_rotate(q, v):
    """Rotate vector v by unit quaternion q."""
    x, y, z, w = q
    vx, vy, vz = v
    tx = 2.0 * (y * vz - z * vy)
    ty = 2.0 * (z * vx - x * vz)
    tz = 2.0 * (x * vy - y * vx)
    return (vx + w * tx + (y * tz - z * ty),
            vy + w * ty + (z * tx - x * tz),
            vz + w * tz + (x * ty - y * tx))


def q_from_axis_angle(axis, angle):
    s = math.sin(angle * 0.5)
    return (axis[0] * s, axis[1] * s, axis[2] * s, math.cos(angle * 0.5))


def q_angle_deg(a, b):
    """Angle in degrees between two rotations, ignoring the quaternion sign."""
    # atan2 on the relative rotation keeps full precision near zero, where acos loses half the digits.
    r = q_mul(q_conj(a), b)
    return math.degrees(2.0 * math.atan2(math.sqrt(r[0] * r[0] + r[1] * r[1] + r[2] * r[2]), abs(r[3])))


def q_slerp(a, b, t):
    d = q_dot(a, b)
    if d < 0.0:
        b = (-b[0], -b[1], -b[2], -b[3])
        d = -d
    if d > 0.9995:
        return q_normalize(tuple(a[i] + (b[i] - a[i]) * t for i in range(4)))
    th = math.acos(min(1.0, d))
    s = math.sin(th)
    wa = math.sin((1.0 - t) * th) / s
    wb = math.sin(t * th) / s
    return tuple(a[i] * wa + b[i] * wb for i in range(4))


def twist_angle(q, axis):
    """Angle in radians of the twist part of q about a unit axis (swing twist decomposition)."""
    p = q[0] * axis[0] + q[1] * axis[1] + q[2] * axis[2]
    return 2.0 * math.atan2(p, q[3])


def v_add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def v_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def v_scale(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def v_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def v_cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def v_len(a):
    return math.sqrt(v_dot(a, a))


def v_lerp(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(len(a)))


def qs_mul(a, b):
    """a * b: the transform that applies b first, then a (world = parent * local)."""
    at, ar, a_s = a
    bt, br, bs = b
    scaled = (bt[0] * a_s[0], bt[1] * a_s[1], bt[2] * a_s[2])
    return (v_add(at, q_rotate(ar, scaled)), q_mul(ar, br),
            (a_s[0] * bs[0], a_s[1] * bs[1], a_s[2] * bs[2]))


def qs_inverse(a):
    """Inverse so that qs_mul(qs_inverse(a), a) is identity (exact for uniform scale)."""
    t, r, s = a
    ri = q_conj(r)
    si = (1.0 / s[0] if s[0] else 0.0, 1.0 / s[1] if s[1] else 0.0, 1.0 / s[2] if s[2] else 0.0)
    v = q_rotate(ri, (-t[0], -t[1], -t[2]))
    return ((v[0] * si[0], v[1] * si[1], v[2] * si[2]), ri, si)


def qs_mul_inverse_mul(a, b):
    """a^-1 * b, the form Havok uses for local transforms and additive deltas."""
    return qs_mul(qs_inverse(a), b)


def qs_lerp(a, b, t):
    return (v_lerp(a[0], b[0], t), q_slerp(a[1], b[1], t), v_lerp(a[2], b[2], t))


def make_continuous(quats):
    """Flip signs so each quaternion has a non negative dot with the one before it."""
    out = []
    prev = None
    for q in quats:
        if prev is not None and q_dot(q, prev) < 0.0:
            q = (-q[0], -q[1], -q[2], -q[3])
        out.append(q)
        prev = q
    return out


def world_transforms(local_row, parents):
    """World transforms of one frame from locals and a parent index table (parents first)."""
    world = [None] * len(local_row)
    for i, p in enumerate(parents):
        world[i] = local_row[i] if p < 0 else qs_mul(world[p], local_row[i])
    return world
