"""Benchmark families as msolve-format text (variables, characteristic, polynomials).

Every generator returns (variables, polynomials) with polynomials as strings over the integers;
`to_ms` reduces nothing itself: the engine and msolve read coefficients modulo the characteristic.
Random families take an explicit seed so every instance is reproducible.
"""

from __future__ import annotations

import itertools
import random
import re


def normalize(poly: str, variables: list[str], p: int) -> str:
    """Collect like terms modulo p and print each monomial once (msolve 0.6.5 does not merge
    repeated monomials, so every instance is written in this form)."""
    acc: dict[tuple, int] = {}
    for sign, body in re.findall(r"([+-]?)([^+-]+)", poly.replace(" ", "")):
        c, e = 1, [0] * len(variables)
        for f in body.split("*"):
            if f[0].isdigit():
                c *= int(f)
            else:
                v, _, k = f.partition("^")
                e[variables.index(v)] += int(k) if k else 1
        key = tuple(e)
        acc[key] = (acc.get(key, 0) + (-c if sign == "-" else c)) % p
    key = lambda e: (-sum(e), [-x for x in reversed(e)])     # grevlex, largest first
    terms = [_term(c, dict(zip(variables, e))) for e, c in sorted(acc.items(), key=lambda kv: key(kv[0])) if c]
    return _sum(terms)


def to_ms(variables: list[str], polys: list[str], p: int) -> str:
    polys = [normalize(f, variables, p) for f in polys]
    return ",".join(variables) + "\n" + str(p) + "\n" + ",\n".join(polys) + "\n"


def _term(c: int, mono: dict[str, int]) -> str:
    parts = [str(c)] + [v if e == 1 else f"{v}^{e}" for v, e in mono.items() if e]
    return "*".join(parts)


def _sum(terms: list[str]) -> str:
    s = "+".join(t for t in terms if t)
    return s.replace("+-", "-") if s else "0"


def katsura(n: int):
    """Katsura-n: n+1 unknowns x0..xn."""
    xs = [f"x{i}" for i in range(n + 1)]
    X = lambda i: xs[abs(i)] if abs(i) <= n else None
    polys = []
    for m in range(n):
        terms = []
        for l in range(-n, n + 1):
            a, b = X(l), X(m - l)
            if a and b:
                terms.append(f"{a}^2" if a == b else f"{a}*{b}")   # msolve misreads x*x
        terms.append(f"-{xs[m]}")
        polys.append(_sum(terms))
    polys.append(_sum([X(l) for l in range(-n, n + 1)] + ["-1"]))
    return xs, polys


def cyclic(n: int):
    xs = [f"x{i}" for i in range(n)]
    polys = []
    for k in range(1, n):
        polys.append(_sum(["*".join(xs[(i + j) % n] for j in range(k)) for i in range(n)]))
    polys.append("*".join(xs) + "-1")
    return xs, polys


def eco(n: int):
    xs = [f"x{i}" for i in range(1, n + 1)]
    polys = []
    for k in range(1, n - 1):
        inner = [xs[k - 1]] + [f"{xs[i - 1]}*{xs[i + k - 1]}" for i in range(1, n - k)]
        polys.append(_sum([f"{t}*{xs[n - 1]}" for t in inner] + [f"-{k}"]))
    polys.append(_sum(xs[: n - 1] + ["1"]))
    return xs, polys


def noon(n: int):
    xs = [f"x{i}" for i in range(1, n + 1)]
    polys = []
    for i in range(n):
        terms = [f"10*{xs[i]}*{xs[j]}^2" for j in range(n) if j != i]
        polys.append(_sum(terms + [f"-11*{xs[i]}", "10"]))
    return xs, polys


def reimer(n: int):
    xs = [f"x{i}" for i in range(1, n + 1)]
    polys = []
    for k in range(2, n + 2):
        polys.append(_sum([f"{2 if i % 2 == 0 else -2}*{xs[i]}^{k}" for i in range(n)] + ["-1"]))
    return xs, polys


def _monomials(nv: int, maxdeg: int):
    for d in range(maxdeg + 1):
        for c in itertools.combinations_with_replacement(range(nv), d):
            e = [0] * nv
            for i in c:
                e[i] += 1
            yield e


def random_dense(nv: int, neq: int, d: int, p: int, seed: int):
    """neq random dense polynomials of degree d in nv variables (all coefficients nonzero mod p)."""
    rng = random.Random(seed)
    xs = [f"x{i}" for i in range(1, nv + 1)]
    mons = list(_monomials(nv, d))
    polys = []
    for _ in range(neq):
        polys.append(_sum([_term(rng.randrange(1, p), dict(zip(xs, e))) for e in mons]))
    return xs, polys


def critical_points(nv: int, d: int, p: int, seed: int):
    """Critical points of the projection onto x1 restricted to f = 0, f random dense of degree d:
    f, df/dx2, ..., df/dxn (a zero-dimensional system for generic f)."""
    rng = random.Random(seed)
    xs = [f"x{i}" for i in range(1, nv + 1)]
    mons = list(_monomials(nv, d))
    coef = {tuple(e): rng.randrange(1, p) for e in mons}
    polys = [_sum([_term(c, dict(zip(xs, e))) for e, c in coef.items()])]
    for v in range(1, nv):
        terms = []
        for e, c in coef.items():
            if e[v]:
                e2 = list(e); e2[v] -= 1
                terms.append(_term(c * e[v] % p, dict(zip(xs, e2))))
        polys.append(_sum(terms))
    return xs, polys


FAMILIES = {
    "katsura": katsura,
    "cyclic": cyclic,
    "eco": eco,
    "noon": noon,
    "reimer": reimer,
}


def _padd(a, b, p, c=1):
    out = dict(a)
    for e, v in b.items():
        w = (out.get(e, 0) + c * v) % p
        if w: out[e] = w
        else: out.pop(e, None)
    return out


def _pmul(a, b, p):
    out = {}
    for e1, v1 in a.items():
        for e2, v2 in b.items():
            e = tuple(x + y for x, y in zip(e1, e2))
            out[e] = (out.get(e, 0) + v1 * v2) % p
    return {e: v for e, v in out.items() if v}


def minrank(m: int, r: int, k: int, p: int, seed: int):
    """MinRank: rank(M0 + y1 M1 + ... + yk Mk) <= r, as all (r+1)-minors of the m x m matrix
    (random entries mod p). With k = (m-r)^2 the system is zero-dimensional for generic data.
    Minors are expanded mod p by Laplace expansion over memoised column subsets."""
    rng = random.Random(seed)
    ys = [f"y{i}" for i in range(1, k + 1)]
    zero = (0,) * k
    M = [[None] * m for _ in range(m)]
    for i in range(m):
        for j in range(m):
            ent = {zero: rng.randrange(p)}
            for t in range(k):
                e = [0] * k; e[t] = 1
                ent[tuple(e)] = rng.randrange(p)
            M[i][j] = {e: v for e, v in ent.items() if v}
    polys = []
    for rows in itertools.combinations(range(m), r + 1):
        # D[cols] = det of rows[:len(cols)] x cols
        D = {(): {zero: 1}}
        for depth, row in enumerate(rows):
            ND = {}
            for cols in itertools.combinations(range(m), depth + 1):
                acc = {}
                for pos, c in enumerate(cols):
                    rest = cols[:pos] + cols[pos + 1:]
                    term = _pmul(M[row][c], D[rest], p)
                    acc = _padd(acc, term, p, -1 if (depth + pos) % 2 else 1)
                ND[cols] = acc
            D = ND
        for cols, det in D.items():
            terms = [_term(v, dict(zip(ys, e))) for e, v in det.items()]
            if terms:
                polys.append(_sum(terms))
    return ys, polys


def planted_mq(nv: int, neq: int, p: int, seed: int):
    """neq random dense quadratic polynomials in nv variables with a common planted root (as in MQ
    challenges); for neq > nv the system is overdetermined and generically has only that root."""
    rng = random.Random(seed)
    xs = [f"x{i}" for i in range(1, nv + 1)]
    root = [rng.randrange(p) for _ in range(nv)]
    mons = [e for e in _monomials(nv, 2) if sum(e) > 0]
    polys = []
    for _ in range(neq):
        coef = {tuple(e): rng.randrange(1, p) for e in mons}
        val = 0
        for e, c in coef.items():
            t = c
            for v, k in enumerate(e):
                t = t * pow(root[v], k, p) % p
            val = (val + t) % p
        terms = [_term(c, dict(zip(xs, e))) for e, c in coef.items()]
        terms.append(str((-val) % p))
        polys.append(_sum(terms))
    return xs, polys


def _solve_mod(A: list[list[int]], b: list[int], p: int) -> list[int] | None:
    """Solve the square system A x = b mod p (Gauss–Jordan); None if singular."""
    n = len(A)
    M = [row[:] + [bi] for row, bi in zip(A, b)]
    for c in range(n):
        piv = next((r for r in range(c, n) if M[r][c] % p), None)
        if piv is None:
            return None
        M[c], M[piv] = M[piv], M[c]
        inv = pow(M[c][c], -1, p)
        M[c] = [v * inv % p for v in M[c]]
        for r in range(n):
            if r != c and M[r][c]:
                f = M[r][c]
                M[r] = [(vr - f * vc) % p for vr, vc in zip(M[r], M[c])]
    return [M[r][n] for r in range(n)]


def _quad_through(conditions: list[dict], mons: list[tuple], free: list[tuple], rng, p: int) -> dict:
    """A random quadratic polynomial (coefficients on `mons`) satisfying the linear `conditions`
    (each a dict monomial -> weight, meaning sum weight*coef = 0); the coefficients of `free`
    monomials are solved for, all others are random."""
    while True:
        coef = {e: rng.randrange(1, p) for e in mons if e not in free}
        A = [[cond.get(e, 0) % p for e in free] for cond in conditions]
        b = [(-sum(cond.get(e, 0) * c for e, c in coef.items())) % p for cond in conditions]
        sol = _solve_mod(A, b, p)
        if sol is not None and all(sol):
            coef.update(zip(free, sol))
            return coef


def _eval_mon(e: tuple, pt: list[int], p: int) -> int:
    v = 1
    for x, k in zip(pt, e):
        v = v * pow(x, k, p) % p
    return v


def points_mq(nv: int, neq: int, npts: int, p: int, seed: int):
    """neq random dense quadratics in nv variables through npts random points (npts <= nv + 1).
    For neq > nv the ideal is generically the radical ideal of those points: an overdetermined
    zero-dimensional system whose reduced basis is not linear when npts > 1."""
    rng = random.Random(seed)
    xs = [f"x{i}" for i in range(1, nv + 1)]
    pts = [[rng.randrange(p) for _ in range(nv)] for _ in range(npts)]
    mons = [tuple(e) for e in _monomials(nv, 2)]
    free = [e for e in mons if sum(e) <= 1][:npts]                 # constant and linear terms
    polys = []
    for _ in range(neq):
        conds = [{e: _eval_mon(e, pt, p) for e in mons} for pt in pts]
        coef = _quad_through(conds, mons, free, rng, p)
        polys.append(_sum([_term(c, dict(zip(xs, e))) for e, c in coef.items()]))
    return xs, polys


def line_mq(nv: int, neq: int, p: int, seed: int):
    """neq random dense quadratics in nv variables that all vanish on a random line
    {a + t b}: an overdetermined positive-dimensional system."""
    rng = random.Random(seed)
    xs = [f"x{i}" for i in range(1, nv + 1)]
    a = [rng.randrange(p) for _ in range(nv)]
    b = [rng.randrange(1, p) for _ in range(nv)]
    mons = [tuple(e) for e in _monomials(nv, 2)]
    # q(a + t b) = c0 + c1 t + c2 t^2 must vanish identically: three linear conditions
    conds = [{}, {}, {}]
    for e in mons:
        # expand prod_i (a_i + t b_i)^{e_i} for total degree <= 2
        poly = {0: 1}
        for i, k in enumerate(e):
            for _ in range(k):
                nxt = {}
                for d, v in poly.items():
                    nxt[d] = (nxt.get(d, 0) + v * a[i]) % p
                    nxt[d + 1] = (nxt.get(d + 1, 0) + v * b[i]) % p
                poly = nxt
        for d, v in poly.items():
            conds[d][e] = v
    # unknowns: constant, x1 and x1^2 (the t^2 condition involves quadratic monomials only)
    x1 = tuple([1] + [0] * (nv - 1)); x1sq = tuple([2] + [0] * (nv - 1))
    free = [tuple([0] * nv), x1, x1sq]
    polys = []
    for _ in range(neq):
        coef = _quad_through(conds, mons, free, rng, p)
        polys.append(_sum([_term(c, dict(zip(xs, e))) for e, c in coef.items()]))
    return xs, polys


def mixed_degree(nv: int, p: int, seed: int, density: float = 1.0):
    """Square system whose i-th equation is a random polynomial of degree i+1 (i = 1..nv), dense
    (density 1) or with each monomial kept with probability `density` (pure powers always kept)."""
    rng = random.Random(seed)
    xs = [f"x{i}" for i in range(1, nv + 1)]
    polys = []
    for k in range(nv):
        d = k + 2
        terms = []
        for e in _monomials(nv, d):
            if sum(e) == 0 or max(e) == sum(e) == d or rng.random() < density:
                terms.append(_term(rng.randrange(1, p), dict(zip(xs, e))))
        polys.append(_sum(terms))
    return xs, polys
