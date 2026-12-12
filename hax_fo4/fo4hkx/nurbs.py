"""Tolerance-driven B-spline fit: a port of Havok's hkaNURBS (Animation/Internal/Compression/Spline).

``approximate_curve`` is hkaNURBS::ApproximateCurve in its parametric form: algorithm A9.10
of Piegl and Tiller, The NURBS Book, built from knot removal with an error bound (A9.8, A9.9),
knot removal (A5.8), degree elevation (A5.9) and a pinned least squares fit (eq. 9.63 to 9.67).

Differences from the C++ code, all deliberate:
- Sample parameters are the frame indices 0..m, not seconds. The algorithm does not depend on
  the time scale, and knots stay exact integers.
- Arithmetic is double precision. Havok uses float32, so knot choices can differ on borderline
  channels.
- DegreeLowerKnotVector keeps one knot too many in the C++ code (harmless there because the next
  call ignores it). This port lowers the vector exactly.
"""
import math

INF = float("inf")


def find_span(n, p, u, U):
    """A2.1: index i with U[i] <= u < U[i+1] (n for the last knot)."""
    if u >= U[n + 1]:
        return n
    low, high = p, n + 1
    mid = (low + high) // 2
    while u < U[mid] or u >= U[mid + 1]:
        if u < U[mid]:
            high = mid
        else:
            low = mid
        mid = (low + high) // 2
    return mid


def basis_funs(i, u, p, U):
    """A2.2: the p+1 non-zero basis functions N[i-p..i] at u."""
    N = [1.0] + [0.0] * p
    left = [0.0] * (p + 1)
    right = [0.0] * (p + 1)
    for j in range(1, p + 1):
        left[j] = u - U[i + 1 - j]
        right[j] = U[i + j] - u
        saved = 0.0
        for r in range(j):
            temp = N[r] / (right[r + 1] + left[j - r])
            N[r] = saved + right[r + 1] * temp
            saved = left[j - r] * temp
        N[j] = saved
    return N


def one_basis_fun(p, m, U, i, u):
    """A2.4: N[i,p](u)."""
    if (i == 0 and u == U[0]) or (i == m - p - 1 and u == U[m]):
        return 1.0
    if u < U[i] or u >= U[i + p + 1]:
        return 0.0
    N = [1.0 if U[i + j] <= u < U[i + j + 1] else 0.0 for j in range(p + 1)]
    for k in range(1, p + 1):
        saved = 0.0 if N[0] == 0.0 else ((u - U[i]) * N[0]) / (U[i + k] - U[i])
        for j in range(p - k + 1):
            uleft = U[i + j + 1]
            uright = U[i + j + k + 1]
            if N[j + 1] == 0.0:
                N[j] = saved
                saved = 0.0
            else:
                temp = N[j + 1] / (uright - uleft)
                N[j] = saved + (uright - u) * temp
                saved = (u - uleft) * temp
    return N[0]


def curve_point(n, p, U, P, u):
    """A3.1."""
    span = find_span(n, p, u, U)
    N = basis_funs(span, u, p, U)
    dim = len(P[0])
    out = [0.0] * dim
    for i in range(p + 1):
        w = N[i]
        c = P[span - p + i]
        for d in range(dim):
            out[d] += w * c[d]
    return out


def _dist(a, b):
    return math.sqrt(sum((x - y) * (x - y) for x, y in zip(a, b)))


def _comb(a, x, b, y):
    return [a * u + b * v for u, v in zip(x, y)]


def _multiplicity(i, m, U):
    v = U[i]
    s = 1
    j = i + 1
    while j <= m and U[j] == v:
        s += 1
        j += 1
    j = i - 1
    while j >= 0 and U[j] == v:
        s += 1
        j -= 1
    return s


def _removal_work(p, U, P, r, s):
    """Shared core of A9.8 and A5.8 for one removal of knot U[r] with multiplicity s."""
    u = U[r]
    ordr = p + 1
    last = r - s
    first = r - p
    off = first - 1
    temp = [None] * (2 * p + 3)
    temp[0] = P[off]
    temp[last + 1 - off] = P[last + 1]
    i, j = first, last
    ii, jj = 1, last - off
    while j - i > 0:
        alfi = (u - U[i]) / (U[i + ordr] - U[i])
        alfj = (u - U[j]) / (U[j + ordr] - U[j])
        temp[ii] = [(a - (1.0 - alfi) * b) / alfi for a, b in zip(P[i], temp[ii - 1])]
        temp[jj] = [(a - alfj * b) / (1.0 - alfj) for a, b in zip(P[j], temp[jj + 1])]
        i += 1
        ii += 1
        j -= 1
        jj -= 1
    return temp, i, j, ii, jj, off, first, last


def removal_bound(p, U, P, r, s):
    """A9.8: error bound for removing the knot U[r] once."""
    temp, i, j, ii, jj, _, _, _ = _removal_work(p, U, P, r, s)
    if j - i < 0:
        return _dist(temp[ii - 1], temp[jj + 1])
    u = U[r]
    alfi = (u - U[i]) / (U[i + p + 1] - U[i])
    return _dist(P[i], _comb(alfi, temp[ii + 1], 1.0 - alfi, temp[ii - 1]))


def remove_knot(n, p, U, P, r, s):
    """A5.8 for one removal without a tolerance test. Edits U and P in place."""
    m = n + p + 1
    fout = (2 * r - s - p) // 2
    temp, _, _, _, _, off, first, last = _removal_work(p, U, P, r, s)
    i, j = first, last
    while j - i > 0:
        P[i] = temp[i - off]
        P[j] = temp[j - off]
        i += 1
        j -= 1
    del U[r]
    j = fout
    for k in range(fout + 1, n + 1):
        P[j] = P[k]
        j += 1
    P.pop()
    del m


def _is_unique(i, U, m):
    return i == m or U[i] != U[i + 1]


def _compute_bounds(n, p, U, P, B, lo, hi):
    m = n + p + 1
    for i in range(lo, hi + 1):
        B[i] = INF
    for i in range(lo, hi + 1):
        if _is_unique(i, U, m):
            B[i] = removal_bound(p, U, P, i, _multiplicity(i, m, U))


def remove_knots_bound(n, p, U, P, mb, e, E, havok_bound=False):
    """A9.9: remove every knot that keeps the accumulated error at each sample within E.

    Samples sit at the integer parameters 0..mb. Returns the new n. Edits U, P and e.

    When p + multiplicity is odd, A5.8 keeps the control point computed from the right and
    drops the one from the left. The curve then changes by alfi * B * N[r-k], not by the
    (1 - alpha) * B * N[r-k+1] of eq. 9.83 that Havok charges, so Havok's accounting can let a
    channel drift past E. havok_bound=True reproduces Havok. The default charges the true
    change, which keeps the bound."""
    m = n + p + 1
    B = [INF] * (m + 1)
    _compute_bounds(n, p, U, P, B, p + 1, m - p - 1)
    while True:
        r = min(range(m + 1), key=B.__getitem__) if m >= 0 else -1
        if r < 0 or B[r] == INF:
            break
        s = _multiplicity(r, m, U)
        if (p + s) % 2 == 0:
            k = (p + s) // 2
            alpha = 0.0
            nk = r - k
        else:
            k = (p + s + 1) // 2
            if havok_bound:
                alpha = (U[r] - U[r - k + 1]) / (U[r - k + p + 2] - U[r - k + 1])
                nk = r - k + 1
            else:
                nk = r - k
                alpha = 1.0 - (U[r] - U[nk]) / (U[nk + p + 1] - U[nk])
        ublo = max(0, min(mb + 1, int(math.ceil(U[nk]))))
        ubhi = max(0, min(mb + 1, int(math.ceil(U[nk + p + 1])))) - 1
        scale = B[r] * (1.0 - alpha)
        cand = []
        removable = True
        for q in range(ublo, ubhi + 1):
            t = e[q] + scale * one_basis_fun(p, m, U, nk, float(q))
            cand.append(t)
            if t > E:
                removable = False
                break
        if not removable:
            B[r] = INF
            continue
        e[ublo:ubhi + 1] = cand
        remove_knot(n, p, U, P, r, s)
        m -= 1
        n -= 1
        if m + 1 <= 2 * (p + 1):
            break
        del B[r]
        lo = max(r - p, p + 1)
        hi = min(r + p - s, n)
        while not _is_unique(lo, U, m):
            lo += 1
        while not _is_unique(hi, U, m):
            hi += 1
        _compute_bounds(n, p, U, P, B, lo, hi)
    return n


def elevate_knot_vector(U):
    """One more copy of every distinct knot. Returns (new vector, number of distinct values)."""
    out = []
    count = 0
    for i, v in enumerate(U):
        out.append(v)
        if i == len(U) - 1 or U[i + 1] != v:
            out.append(v)
            count += 1
    return out, count


def degree_elevate_curve(n, p, U, P):
    """A5.9 with t = 1. Returns (n, U, P) of the same curve at degree p + 1."""
    t = 1
    m = n + p + 1
    ph = p + t
    ph2 = ph // 2
    dim = len(P[0])
    zero = [0.0] * dim
    distinct = 1 + sum(1 for i in range(m) if U[i] != U[i + 1])
    nh = m + distinct * t - (p + t + 1)
    Uh = [0.0] * (nh + ph + 2)
    Qw = [zero] * (nh + 1)
    bezalfs = [[0.0] * (p + 1) for _ in range(ph + 1)]
    bezalfs[0][0] = bezalfs[ph][p] = 1.0
    for i in range(1, ph2 + 1):
        inv = 1.0 / math.comb(ph, i)
        for j in range(max(0, i - t), min(p, i) + 1):
            bezalfs[i][j] = inv * math.comb(p, j) * math.comb(t, i - j)
    for i in range(ph2 + 1, ph):
        for j in range(max(0, i - t), min(p, i) + 1):
            bezalfs[i][j] = bezalfs[ph - i][p - j]
    bpts = [list(P[i]) for i in range(p + 1)]
    ebpts = [zero] * (ph + 1)
    nextbpts = [zero] * (p + 1)
    alfs = [0.0] * (p + 1)
    kind = ph + 1
    r = -1
    a = p
    b = p + 1
    cind = 1
    ua = U[0]
    Qw[0] = list(P[0])
    for i in range(ph + 1):
        Uh[i] = ua
    while b < m:
        i = b
        while b < m and U[b] == U[b + 1]:
            b += 1
        mul = b - i + 1
        ub = U[b]
        oldr = r
        r = p - mul
        lbz = (oldr + 2) // 2 if oldr > 0 else 1
        rbz = ph - (r + 1) // 2 if r > 0 else ph
        if r > 0:
            numer = ub - ua
            for k in range(p, mul, -1):
                alfs[k - mul - 1] = numer / (U[a + k] - ua)
            for j in range(1, r + 1):
                save = r - j
                s = mul + j
                for k in range(p, s - 1, -1):
                    bpts[k] = _comb(alfs[k - s], bpts[k], 1.0 - alfs[k - s], bpts[k - 1])
                nextbpts[save] = bpts[p]
        for i in range(lbz, ph + 1):
            acc = [0.0] * dim
            for j in range(max(0, i - t), min(p, i) + 1):
                w = bezalfs[i][j]
                bj = bpts[j]
                for d in range(dim):
                    acc[d] += w * bj[d]
            ebpts[i] = acc
        if oldr > 1:
            first = kind - 2
            last = kind
            den = ub - ua
            bet = (ub - Uh[kind - 1]) / den
            for tr in range(1, oldr):
                i = first
                j = last
                kj = j - kind + 1
                while j - i > tr:
                    if i < cind:
                        alf = (ub - Uh[i]) / (ua - Uh[i])
                        Qw[i] = _comb(alf, Qw[i], 1.0 - alf, Qw[i - 1])
                    if j >= lbz:
                        if j - tr <= kind - ph + oldr:
                            gam = (ub - Uh[j - tr]) / den
                            ebpts[kj] = _comb(gam, ebpts[kj], 1.0 - gam, ebpts[kj + 1])
                        else:
                            ebpts[kj] = _comb(bet, ebpts[kj], 1.0 - bet, ebpts[kj + 1])
                    i += 1
                    j -= 1
                    kj -= 1
                first -= 1
                last += 1
        if a != p:
            for i in range(ph - oldr):
                Uh[kind] = ua
                kind += 1
        for j in range(lbz, rbz + 1):
            Qw[cind] = ebpts[j]
            cind += 1
        if b < m:
            for j in range(r):
                bpts[j] = nextbpts[j]
            for j in range(r, p + 1):
                bpts[j] = list(P[b - p + j])
            a = b
            b += 1
            ua = ub
        else:
            for i in range(ph + 1):
                Uh[kind + i] = ub
    return nh, Uh, Qw


def _is_well_posed(n, p, U, m):
    """Every distinct knot span must hold a sample strictly inside it (samples at 0..m)."""
    for i in range(n + 1):
        k = i + p
        if _is_unique(k, U, n + p + 1) and k < n + p + 1:
            lo, hi = U[k], U[k + 1]
            # An integer strictly between the two knots.
            if math.floor(lo) + 1 >= hi:
                return False
    return True


def _solve_cg(rows, x, b, maxiter, tol):
    """Conjugate gradient on the normal equations, one column. rows[i] = [(col, value)]."""
    n = len(x)

    def mul(v):
        return [sum(c * v[j] for j, c in row) for row in rows]

    ax = mul(x)
    r = [b[i] - ax[i] for i in range(n)]
    d = list(r)
    dnew = sum(v * v for v in r)
    tol2 = tol * tol
    for _ in range(maxiter):
        if dnew < tol2:
            return True
        q = mul(d)
        dq = sum(d[i] * q[i] for i in range(n))
        if dq == 0.0:
            return False
        a = dnew / dq
        for i in range(n):
            x[i] += a * d[i]
            r[i] -= a * q[i]
        dold = dnew
        dnew = sum(v * v for v in r)
        beta = dnew / dold
        for i in range(n):
            d[i] = r[i] + beta * d[i]
    return False


def _solve_banded(A, B, bw):
    """Symmetric positive definite band solve. A[i][k] holds entry (i, i + k - bw). Returns X or None."""
    n = len(A)
    A = [list(r) for r in A]
    X = [list(r) for r in B]
    for i in range(n):
        piv = A[i][bw]
        if piv <= 1e-14:
            return None
        for r in range(i + 1, min(n, i + bw + 1)):
            f = A[r][bw - (r - i)] / piv
            if f == 0.0:
                continue
            for c in range(i, min(n, i + bw + 1)):
                A[r][bw + c - r] -= f * A[i][bw + c - i]
            xr, xi = X[r], X[i]
            for d in range(len(xr)):
                xr[d] -= f * xi[d]
    for i in range(n - 1, -1, -1):
        xi = X[i]
        for c in range(i + 1, min(n, i + bw + 1)):
            f = A[i][bw + c - i]
            if f:
                xc = X[c]
                for d in range(len(xi)):
                    xi[d] -= f * xc[d]
        piv = A[i][bw]
        X[i] = [v / piv for v in xi]
    return X


def within_tolerance(n, p, U, P, Q, E, accept=1.1):
    """Every sample within accept * E of the curve at its own parameter. hkaNURBS::WithinTolerance
    uses 1.1."""
    lim = E * accept
    for k, q in enumerate(Q):
        if _dist(q, curve_point(n, p, U, P, float(k))) > lim:
            return False
    return True


def least_squares_fit(n, p, U, Q, E, solver="cg", lutol=1e-5, accept=1.1):
    """Pinned least squares fit on knot vector U. Returns the control points or None.

    The fit is rejected, as in Havok, when there are more control points than samples, when a
    knot span holds no interior sample, when the solver fails, or when a sample ends up farther
    than accept * E from the curve (Havok: 1.1)."""
    m = len(Q) - 1
    if n > m:
        return None
    if not _is_well_posed(n, p, U, m):
        return None
    dim = len(Q[0])
    nu = n - 1
    if nu <= 0:
        PP = [list(Q[0]), list(Q[m])][:n + 1]
        return PP if within_tolerance(n, p, U, PP, Q, E, accept) else None
    bw = p
    A = [[0.0] * (2 * bw + 1) for _ in range(nu)]
    rhs = [[0.0] * dim for _ in range(nu)]
    q0, qm = Q[0], Q[m]
    for k in range(1, m):
        span = find_span(n, p, float(k), U)
        N = basis_funs(span, float(k), p, U)
        first = span - p
        n0 = N[0] if first == 0 else 0.0
        nn = N[p] if span == n else 0.0
        qk = Q[k]
        R = [qk[d] - n0 * q0[d] - nn * qm[d] for d in range(dim)]
        for a in range(p + 1):
            ia = first + a
            if ia < 1 or ia > n - 1 or N[a] == 0.0:
                continue
            ra = rhs[ia - 1]
            wa = N[a]
            for d in range(dim):
                ra[d] += wa * R[d]
            row = A[ia - 1]
            for c in range(p + 1):
                ic = first + c
                if 1 <= ic <= n - 1:
                    row[bw + ic - ia] += wa * N[c]
    if solver == "direct":
        X = _solve_banded(A, rhs, bw)
        if X is None:
            return None
    else:
        rows = [[(i + k - bw, v) for k, v in enumerate(A[i]) if v != 0.0 and 0 <= i + k - bw < nu] for i in range(nu)]
        X = [list(Q[i + 1]) for i in range(nu)]
        for d in range(dim):
            x = [X[i][d] for i in range(nu)]
            if not _solve_cg(rows, x, [rhs[i][d] for i in range(nu)], 50, lutol):
                return None
            for i in range(nu):
                X[i][d] = x[i]
    PP = [list(q0)] + X + [list(qm)]
    return PP if within_tolerance(n, p, U, PP, Q, E, accept) else None


def _errors(n, p, U, P, Q):
    return [_dist(q, curve_point(n, p, U, P, float(k))) for k, q in enumerate(Q)]


def approximate_curve(Q, degree, E, solver="cg", havok_bound=False, accept=1.1):
    """Fit samples Q (points at parameters 0..m) to within E. Returns (degree, knots, points).

    Knots are integer-valued floats in sample units. This is A9.10 as Havok runs it."""
    m = len(Q) - 1
    p = degree
    n = m
    U = [0.0] + [float(k) for k in range(m + 1)] + [float(m)]
    P = [list(q) for q in Q]
    e = [0.0] * (m + 1)
    removed = 0
    for deg in range(1, p + 1):
        before = n
        n = remove_knots_bound(n, deg, U, P, m, e, E, havok_bound)
        removed = before - n
        if deg == p:
            break
        U2, distinct = elevate_knot_vector(U)
        n2 = n + distinct - 1
        fit = least_squares_fit(n2, deg + 1, U2, Q, E, solver, accept=accept)
        if fit is not None:
            n, U, P = n2, U2, fit
        else:
            n, U, P = degree_elevate_curve(n, deg, U, P)
        e = _errors(n, deg + 1, U, P, Q)
    if removed == 0:
        return p, U, P
    fit = least_squares_fit(n, p, U, Q, E, solver, accept=accept)
    if fit is not None:
        P = fit
    e = _errors(n, p, U, P, Q)
    remove_knots_bound(n, p, U, P, m, e, E, havok_bound)
    return p, U, P


def linear_curve(Q):
    """The degree 1 curve with one control point per sample. It interpolates every sample."""
    m = len(Q) - 1
    return 1, [0.0] + [float(k) for k in range(m + 1)] + [float(m)], [list(q) for q in Q]
