"""The Program record."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from .scores import Score, StageResult, program_scores

STATUSES = ("queued", "evaluating", "evaluated", "failed", "invalid", "duplicate", "cancelled")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@dataclass
class Program:
    id: str
    parent_id: str | None
    island_id: int | None
    status: str
    source: str
    blocks_hash: str | None = None
    proposal_text: str | None = None
    proposal_format: str | None = None
    rationale: str | None = None
    failure_reason: str | None = None
    fitness: float | None = None
    fitness_stderr: float | None = None
    speedup: float | None = None
    features: tuple[float, ...] | None = None
    model_id: str | None = None
    template_version: str | None = None
    iteration: int = 0
    created_at: str = field(default_factory=now_iso)
    eval_seq: int | None = None          # order in which it became `evaluated`
    stage_results: list[StageResult] = field(default_factory=list)

    @property
    def scores(self) -> dict[str, Score]:
        return program_scores(self.stage_results)

    @property
    def max_attempt(self) -> int:
        return max((r.attempt for r in self.stage_results), default=0)

    def passed_stages(self, attempt: int = 1) -> set[str]:
        return {r.stage for r in self.stage_results if r.attempt == attempt and r.passed}

    def failing_result(self) -> StageResult | None:
        for r in reversed(self.stage_results):
            if not r.passed:
                return r
        return None
