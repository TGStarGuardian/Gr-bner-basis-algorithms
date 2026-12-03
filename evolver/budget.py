"""Budget tracking (spec §3.3 [budget], §14)."""

from __future__ import annotations

import time


class BudgetTracker:
    def __init__(self, budget: dict, evaluations: int = 0, cost: float = 0.0, elapsed_s: float = 0.0):
        self.max_evaluations = budget["max_evaluations"]
        self.max_cost = budget["max_cost_usd"]
        self.max_wall_h = budget["max_wall_clock_h"] or 0
        self.target = budget["target_fitness"]
        self.plateau = budget["plateau_evaluations"] or 0
        self.evaluations = evaluations      # Children that started evaluation
        self.cost = cost
        self._prior_elapsed = elapsed_s
        self._t0 = time.monotonic()

    def record_call(self, cost: float) -> None:
        self.cost += cost

    def record_evaluation(self) -> None:
        self.evaluations += 1

    @property
    def elapsed_s(self) -> float:
        return self._prior_elapsed + time.monotonic() - self._t0

    def exhausted(self, best_fitness: float | None = None, evals_since_best: int = 0,
                  committed: int | None = None) -> str | None:
        """Return the reason the Run must stop starting Proposals, or None.

        `committed` counts Children that started evaluation plus those queued or being proposed,
        so the Run does not pay for Proposals it could never evaluate.
        """
        n = self.evaluations if committed is None else committed
        if n >= self.max_evaluations:
            return f"max_evaluations ({self.max_evaluations}) reached"
        if self.cost >= self.max_cost:
            return f"max_cost_usd ({self.max_cost}) reached (spent ${self.cost:.4f})"
        if self.max_wall_h and self.elapsed_s >= self.max_wall_h * 3600:
            return f"max_wall_clock_h ({self.max_wall_h}) reached"
        if self.target not in (None, 0) and best_fitness is not None and best_fitness >= self.target:
            return f"target_fitness ({self.target}) reached"
        if self.plateau and evals_since_best >= self.plateau:
            return f"no new best for {self.plateau} evaluations (plateau)"
        return None
