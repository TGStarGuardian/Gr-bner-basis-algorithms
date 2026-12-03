"""Scores, Stage results and score merging (spec §3.4, §9.5, §9.6)."""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Score:
    value: float
    stderr: float | None = None
    n: int | None = None

    def to_json(self) -> dict[str, Any]:
        d: dict[str, Any] = {"value": self.value}
        if self.stderr is not None:
            d["stderr"] = self.stderr
        if self.n is not None:
            d["n"] = self.n
        return d


@dataclass
class StageResult:
    stage: str
    attempt: int
    passed: bool
    scores: dict[str, Score] = field(default_factory=dict)
    feedback: str = ""
    duration_s: float = 0.0
    exit_code: int | None = None
    started_at: str = ""


FEEDBACK_MAX = 2000


def _num(x: Any, where: str) -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise ValueError(f"{where}: expected a number, got {x!r}")
    if not math.isfinite(x):
        raise ValueError(f"{where}: not a finite number")
    return float(x)


def parse_score(name: str, raw: Any) -> Score:
    if isinstance(raw, dict):
        if "samples" in raw:
            samples = [_num(s, f"{name}.samples") for s in raw["samples"]]
            if not samples:
                raise ValueError(f"{name}: empty samples")
            n = len(samples)
            value = statistics.median(samples)
            stderr = 1.2533 * statistics.stdev(samples) / math.sqrt(n) if n >= 2 else None
            return Score(value, stderr, n)
        if "value" not in raw:
            raise ValueError(f"{name}: object score needs 'value' or 'samples'")
        stderr = raw.get("stderr")
        n = raw.get("n")
        return Score(_num(raw["value"], name),
                     _num(stderr, f"{name}.stderr") if stderr is not None else None,
                     int(n) if n is not None else None)
    return Score(_num(raw, name))


def parse_result_json(data: Any) -> tuple[bool, dict[str, Score], str]:
    if not isinstance(data, dict):
        raise ValueError("result must be a JSON object")
    if "passed" not in data or not isinstance(data["passed"], bool):
        raise ValueError("result needs a boolean 'passed'")
    scores_raw = data.get("scores", {}) or {}
    if not isinstance(scores_raw, dict):
        raise ValueError("'scores' must be an object")
    scores = {k: parse_score(k, v) for k, v in scores_raw.items()}
    fb = data.get("feedback", "") or ""
    if not isinstance(fb, str):
        fb = str(fb)
    return data["passed"], scores, fb[-FEEDBACK_MAX:]


def merge_scores(attempts: list[Score]) -> Score:
    """Merge one Score over several evaluation attempts (§9.6)."""
    if len(attempts) == 1:
        return attempts[0]
    k = len(attempts)
    if all(a.stderr is not None and a.stderr > 0 for a in attempts):
        w = [1.0 / a.stderr ** 2 for a in attempts]
        value = sum(wi * a.value for wi, a in zip(w, attempts)) / sum(w)
        stderr = math.sqrt(1.0 / sum(w))
    else:
        vals = [a.value for a in attempts]
        value = statistics.fmean(vals)
        stderr = statistics.stdev(vals) / math.sqrt(k)
    n = sum(a.n or 1 for a in attempts)
    return Score(value, stderr, n)


def program_scores(results: list[StageResult]) -> dict[str, Score]:
    """A Program's Scores: the union over its Stages, merged across passed attempts."""
    by_name: dict[str, list[Score]] = {}
    for r in sorted(results, key=lambda r: r.attempt):
        if not r.passed:
            continue
        for name, s in r.scores.items():
            by_name.setdefault(name, []).append(s)
    return {name: merge_scores(v) for name, v in by_name.items()}
