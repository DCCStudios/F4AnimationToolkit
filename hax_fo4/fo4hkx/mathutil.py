"""Quaternion and hkQsTransform arithmetic in plain Python.

Quaternions are (x, y, z, w) tuples. A transform is (T, R, S): translation xyz, rotation
xyzw, scale xyz. The products follow hkQsTransform: ``mul(a, b)`` applies b first, then a.
"""
import math

IDENTITY_Q = (0.0, 0.0, 0.0, 1.0)
IDENTITY = ((0.0, 0.0, 0.0), IDENTITY_Q, (1.0, 1.0, 1.0))


def qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz)


def qconj(q):
    return (-q[0], -q[1], -q[2], q[3])


def qdot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3]


def qnormalize(q):
    n = math.sqrt(qdot(q, q))
    if n == 0.0:
        return IDENTITY_Q
    return (q[0] / n, q[1] / n, q[2] / n, q[3] / n)


def qrotate(q, v):
    """Rotate vector v by unit quaternion q."""
    x, y, z, w = q
    vx, vy, vz = v
    tx = 2.0 * (y * vz - z * vy)
    ty = 2.0 * (z * vx - x * vz)
    tz = 2.0 * (x * vy - y * vx)
    return (vx + w * tx + (y * tz - z * ty),
            vy + w * ty + (z * tx - x * tz),
            vz + w * tz + (x * ty - y * tx))


def qfrom_axis_angle(axis, angle):
    h = 0.5 * angle
    s = math.sin(h)
    return (axis[0] * s, axis[1] * s, axis[2] * s, math.cos(h))


def qangle_degrees(a, b):
    """Angle of the rotation that takes a to b, in degrees."""
    na = math.sqrt(qdot(a, a)) or 1.0
    nb = math.sqrt(qdot(b, b)) or 1.0
    d = min(1.0, abs(qdot(a, b)) / (na * nb))
    return math.degrees(2.0 * math.acos(d))


def _perpendicular(v):
    """Some unit vector at right angles to v."""
    i = min(range(3), key=lambda k: abs(v[k]))
    e = [0.0, 0.0, 0.0]
    e[i] = 1.0
    c = vcross(v, e)
    n = math.sqrt(vdot(c, c)) or 1.0
    return (c[0] / n, c[1] / n, c[2] / n)


def remove_axis_component(q, axis):
    """hkQuaternion::removeAxisComponent: the part of q that is not a turn about axis, as the
    shortest rotation taking axis to where q takes it. Within 1e-3 of parallel it is the
    identity, as in Havok."""
    rotated = qrotate(q, axis)
    d = vdot(axis, rotated)
    if d - 1.0 > -1e-3:
        return IDENTITY_Q
    if d + 1.0 < 1e-3:
        p = _perpendicular(axis)
        return (p[0], p[1], p[2], 0.0)
    c = vcross(axis, rotated)
    n = math.sqrt(vdot(c, c))
    return qfrom_axis_angle((c[0] / n, c[1] / n, c[2] / n), math.acos(max(-1.0, min(1.0, d))))


def twist_angle(q, axis):
    """hkQuaternion::decomposeRestAxis, line for line: q = rest * rotation(axis, angle).
    Returns the angle in radians, in [-pi, pi]."""
    rest = remove_axis_component(q, axis)
    t = qnormalize(qmul(qconj(rest), q))
    a = 2.0 * math.acos(min(1.0, abs(t[3])))
    return -a if t[3] * (t[0] * axis[0] + t[1] * axis[1] + t[2] * axis[2]) < 0.0 else a


def qnlerp(a, b, t):
    """Normalised linear blend that takes the short way round (hkQuaternion::setSlerp stand-in
    for the small steps between neighbouring frames)."""
    s = -1.0 if qdot(a, b) < 0.0 else 1.0
    return qnormalize(tuple(a[i] + (s * b[i] - a[i]) * t for i in range(4)))


def qslerp(a, b, t):
    d = qdot(a, b)
    s = 1.0
    if d < 0.0:
        d, s = -d, -1.0
    if d > 0.9995:
        return qnlerp(a, b, t)
    th = math.acos(min(1.0, d))
    k = math.sin(th)
    wa = math.sin((1.0 - t) * th) / k
    wb = s * math.sin(t * th) / k
    return qnormalize(tuple(wa * a[i] + wb * b[i] for i in range(4)))


def vadd(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def vsub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def vmul(a, b):
    return (a[0] * b[0], a[1] * b[1], a[2] * b[2])


def vscale(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


def vdot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def vcross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def vlerp(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(len(a)))


def tmul(a, b):
    """hkQsTransform::setMul(a, b): translation a.t + a.r * b.t, rotation a.r * b.r, scale
    a.s * b.s. Havok keeps scale apart: the parent's scale does not scale the child's
    translation. Animation filters (additive, motion extraction, local from world) use this."""
    return (vadd(a[0], qrotate(a[1], b[0])), qmul(a[1], b[1]), vmul(a[2], b[2]))


def tinverse(a):
    """hkQsTransform::setInverse: translation -(r^-1 * t), rotation r^-1, scale 1 / s."""
    r = qconj(a[1])
    t = qrotate(r, (-a[0][0], -a[0][1], -a[0][2]))
    return (t, r, tuple(1.0 / s if s != 0.0 else 0.0 for s in a[2]))


def tmul_inverse_mul(a, b):
    """hkQsTransform::setMulInverseMul(a, b) = inverse(a) * b."""
    return tmul(tinverse(a), b)


def tmul_mul_inverse(a, b):
    """hkQsTransform::setMulMulInverse(a, b) = a * inverse(b)."""
    return tmul(a, tinverse(b))


def tmul_scaled(a, b):
    """hkQsTransform::setMulScaled(a, b): as a matrix product, the parent's scale also scales
    the child's translation. Scene filters use this to accumulate node transforms, where HCT
    multiplies matrices. Equal to tmul when a has scale 1."""
    return (vadd(a[0], qrotate(a[1], vmul(b[0], a[2]))), qmul(a[1], b[1]), vmul(a[2], b[2]))


def tinverse_scaled(a):
    """Inverse under tmul_scaled (exact for uniform scale)."""
    inv_s = tuple(1.0 / s if s != 0.0 else 0.0 for s in a[2])
    r = qconj(a[1])
    return (vmul(qrotate(r, (-a[0][0], -a[0][1], -a[0][2])), inv_s), r, inv_s)


def tlerp(a, b, t):
    """hkQsTransform::setInterpolate4: linear translation and scale, normalised quaternion blend."""
    return (vlerp(a[0], b[0], t), qnlerp(a[1], b[1], t), vlerp(a[2], b[2], t))


def tnormalized(a):
    return (tuple(a[0]), qnormalize(a[1]), tuple(a[2]))


# ---- 3x3 matrices as three rows

def mat3_from_quat(q):
    x, y, z, w = q
    return ((1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
            (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
            (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)))


def quat_from_mat3(m):
    """Unit quaternion of an orthonormal, right-handed matrix (rows)."""
    tr = m[0][0] + m[1][1] + m[2][2]
    if tr > 0.0:
        s = math.sqrt(tr + 1.0) * 2.0
        q = ((m[2][1] - m[1][2]) / s, (m[0][2] - m[2][0]) / s, (m[1][0] - m[0][1]) / s, 0.25 * s)
    elif m[0][0] > m[1][1] and m[0][0] > m[2][2]:
        s = math.sqrt(1.0 + m[0][0] - m[1][1] - m[2][2]) * 2.0
        q = (0.25 * s, (m[0][1] + m[1][0]) / s, (m[0][2] + m[2][0]) / s, (m[2][1] - m[1][2]) / s)
    elif m[1][1] > m[2][2]:
        s = math.sqrt(1.0 + m[1][1] - m[0][0] - m[2][2]) * 2.0
        q = ((m[0][1] + m[1][0]) / s, 0.25 * s, (m[1][2] + m[2][1]) / s, (m[0][2] - m[2][0]) / s)
    else:
        s = math.sqrt(1.0 + m[2][2] - m[0][0] - m[1][1]) * 2.0
        q = ((m[0][2] + m[2][0]) / s, (m[1][2] + m[2][1]) / s, 0.25 * s, (m[1][0] - m[0][1]) / s)
    return qnormalize(q)


def mat3_mul(a, b):
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)) for i in range(3))


def mat3_vec(m, v):
    return tuple(m[i][0] * v[0] + m[i][1] * v[1] + m[i][2] * v[2] for i in range(3))


def mat3_det(m):
    return (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
            - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
            + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))


def mat3_inverse(m):
    d = mat3_det(m)
    if abs(d) < 1e-12:
        raise ValueError("matrix is singular")
    c = lambda a, b, c_, e: (m[a][b] * m[c_][e] - m[a][e] * m[c_][b]) / d
    return ((c(1, 1, 2, 2), c(0, 2, 2, 1), c(0, 1, 1, 2)),
            (c(1, 2, 2, 0), c(0, 0, 2, 2), c(0, 2, 1, 0)),
            (c(1, 0, 2, 1), c(0, 1, 2, 0), c(0, 0, 1, 1)))


def decompose_mat3(m, eps=1e-4):
    """Split a 3x3 (rows) into rotation and per-axis scale. Returns (quat, scale, has_skew).

    Scale is the length of each column. A mirrored matrix gets a negative x scale."""
    cols = [(m[0][j], m[1][j], m[2][j]) for j in range(3)]
    sc = [math.sqrt(vdot(c, c)) for c in cols]
    if mat3_det(m) < 0.0:
        sc[0] = -sc[0]
    unit = [vscale(c, 1.0 / s) if s != 0.0 else (0.0, 0.0, 0.0) for c, s in zip(cols, sc)]
    skew = max(abs(vdot(unit[0], unit[1])), abs(vdot(unit[0], unit[2])), abs(vdot(unit[1], unit[2]))) > eps
    rot = tuple(tuple(unit[j][i] for j in range(3)) for i in range(3))
    return quat_from_mat3(rot), tuple(sc), skew
