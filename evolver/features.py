"""Feature space with adaptive intervals (spec §6.2)."""

from __future__ import annotations

from bisect import bisect_right

from .config import FeatureSpec

EVEN_UNTIL = 20       # use an even split of [min, max] while fewer Programs are evaluated
RECOMPUTE_EVERY = 50  # then use quantiles, recomputed every this many new Programs


def quantile(sorted_vals: list[float], q: float) -> float:
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = q * (len(sorted_vals) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1 - frac) + sorted_vals[hi] * frac


class FeatureSpace:
    def __init__(self, specs: list[FeatureSpec]):
        self.specs = specs
        # cut points per feature: len = intervals - 1
        self.cuts: list[list[float]] = [list(s.boundaries) if s.boundaries else [] for s in specs]
        self.values: list[tuple[float, ...]] = []   # feature vectors of all evaluated Programs, in order
        self.last_quantile_at = 0

    @property
    def adaptive(self) -> list[bool]:
        return [s.boundaries is None for s in self.specs]

    def _even_cuts(self, i: int) -> list[float]:
        vals = [v[i] for v in self.values]
        lo, hi = min(vals), max(vals)
        k = self.specs[i].intervals
        return [lo + (hi - lo) * j / k for j in range(1, k)]

    def _quantile_cuts(self, i: int, upto: int) -> list[float]:
        vals = sorted(v[i] for v in self.values[:upto])
        k = self.specs[i].intervals
        return [quantile(vals, j / k) for j in range(1, k)]

    def _schedule_point(self, n: int) -> int:
        """Number of Programs the quantiles are based on, for n evaluated Programs."""
        if n < EVEN_UNTIL:
            return 0
        return EVEN_UNTIL + RECOMPUTE_EVERY * ((n - EVEN_UNTIL) // RECOMPUTE_EVERY)

    def add(self, vec: tuple[float, ...]) -> bool:
        """Record an evaluated Program's Features. Returns True if the intervals changed."""
        self.values.append(vec)
        return self.recompute()

    def recompute(self) -> bool:
        n = len(self.values)
        if n == 0:
            return False
        changed = False
        point = self._schedule_point(n)
        for i, spec in enumerate(self.specs):
            if spec.boundaries is not None:
                continue
            if point == 0:
                new = self._even_cuts(i)
            else:
                new = self._quantile_cuts(i, point)
            if new != self.cuts[i]:
                self.cuts[i] = new
                changed = True
        return changed

    def niche_of(self, vec: tuple[float, ...]) -> tuple[int, ...]:
        out = []
        for i, v in enumerate(vec):
            k = self.specs[i].intervals
            idx = bisect_right(self.cuts[i], v) if self.cuts[i] else 0
            out.append(max(0, min(k - 1, idx)))
        return tuple(out)
