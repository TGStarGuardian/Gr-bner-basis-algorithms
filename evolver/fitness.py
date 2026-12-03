"""Fitness, speedup and the comparison rule (spec §6.4, §6.5)."""

from __future__ import annotations

import importlib.util
import math
from typing import Callable

from .config import RunConfig, ConfigError
from .scores import Score


class FitnessError(Exception):
    pass


class FitnessModel:
    def __init__(self, cfg: RunConfig):
        f = cfg.raw["fitness"]
        self.margin = float(f["margin"])
        self.z = float(f["z"])
        self.score_name: str | None = f["score"]
        self.direction: str | None = f["direction"]
        self.func: Callable[[dict[str, float]], float] | None = None
        if f["function"]:
            file, name = f["function"].split(":", 1)
            path = cfg.problem_dir / file
            spec = importlib.util.spec_from_file_location("evolver_user_fitness", path)
            mod = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(mod)
            except Exception as e:  # noqa: BLE001
                raise ConfigError(f"cannot load {path}: {e}") from e
            if not hasattr(mod, name):
                raise ConfigError(f"{path} has no function {name!r}")
            self.func = getattr(mod, name)

    def fitness(self, scores: dict[str, Score]) -> tuple[float, float | None]:
        if self.func is not None:
            try:
                v = float(self.func({k: s.value for k, s in scores.items()}))
            except Exception as e:  # noqa: BLE001
                raise FitnessError(f"fitness function failed: {e}") from e
            if not math.isfinite(v):
                raise FitnessError("fitness function returned a non-finite value")
            return v, None
        if self.score_name not in scores:
            raise FitnessError(f"Fitness Score {self.score_name!r} was not reported by any Stage")
        s = scores[self.score_name]
        return (s.value if self.direction == "maximize" else -s.value), s.stderr

    def speedup(self, scores: dict[str, Score], fitness: float,
                seed_scores: dict[str, Score] | None, seed_fitness: float | None) -> float | None:
        if self.func is not None:
            if seed_fitness is not None and fitness > 0 and seed_fitness > 0:
                return fitness / seed_fitness
            return None
        if not seed_scores or self.score_name not in seed_scores or self.score_name not in scores:
            return None
        seed, val = seed_scores[self.score_name].value, scores[self.score_name].value
        try:
            return seed / val if self.direction == "minimize" else val / seed
        except ZeroDivisionError:
            return None

    def better(self, fa: float, sea: float | None, fb: float, seb: float | None) -> bool:
        """Is A better than B (§6.5)?"""
        delta = fa - fb
        if not delta > self.margin * abs(fb):
            return False
        if sea is not None or seb is not None:
            se = math.sqrt((sea or 0.0) ** 2 + (seb or 0.0) ** 2)
            if not delta > self.z * se:
                return False
        return True
