"""The Program database: Archive, Islands, Niche grids, Migration, resets (spec §6).

All mutation happens on the Run's asyncio event loop with no awaits inside methods, so every
call is atomic with respect to other coroutines: the database behaves as a single-writer actor.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from .blocks import blocks_hash, complexity, length
from .config import RunConfig
from .features import FeatureSpace
from .fitness import FitnessError, FitnessModel
from .program import Program
from .scores import Score
from .store import RunStore


@dataclass
class Island:
    id: int
    members: list[str] = field(default_factory=list)
    grid: dict[tuple[int, ...], str] = field(default_factory=dict)
    eval_count: int = 0


@dataclass
class FinishOutcome:
    new_elite: bool = False
    new_best: bool = False
    reevaluate: bool = False


class ProgramDatabase:
    def __init__(self, cfg: RunConfig, store: RunStore | None, fitness: FitnessModel, rng: random.Random):
        self.cfg = cfg
        self.store = store
        self.fm = fitness
        self.rng = rng
        self.is_python = cfg.source_path.suffix == ".py"
        self.programs: dict[str, Program] = {}
        self.islands = [Island(i) for i in range(cfg.raw["islands"]["count"])]
        self.space = FeatureSpace(cfg.features)
        self.best_id: str | None = None
        self.seed_id: str | None = None
        self.seed_scores: dict[str, Score] | None = None
        self.seed_fitness: float | None = None
        self.next_iteration = 0
        self.total_evals = 0          # evaluated Children across the Run (for resets)
        self.hash_index: dict[str, str] = {}
        self._length: dict[str, float] = {}
        self._reported_missing: set[str] = set()
        self.last_new_best_eval = 0   # eval_seq at which the best last changed (plateau)

    # ------------------------------------------------------------------ helpers
    def _event(self, type_: str, **kw) -> None:
        if self.store:
            self.store.event(type_, **kw)

    def _save(self, p: Program) -> None:
        if self.store:
            self.store.save_program(p)

    def get(self, pid: str) -> Program:
        return self.programs[pid]

    def new_id(self) -> tuple[str, int]:
        it = self.next_iteration
        self.next_iteration += 1
        return f"p{it:05d}", it

    def length_of(self, p: Program) -> float:
        if p.id not in self._length:
            self._length[p.id] = length(p.source)
        return self._length[p.id]

    def wins(self, a: Program, b: Program) -> bool:
        """Should `a` take a Niche held by `b`? (§6.5, ties go to shorter code)"""
        if self.fm.better(a.fitness, a.fitness_stderr, b.fitness, b.fitness_stderr):
            return True
        if self.fm.better(b.fitness, b.fitness_stderr, a.fitness, a.fitness_stderr):
            return False
        return self.length_of(a) < self.length_of(b)

    def is_better(self, a: Program, b: Program) -> bool:
        return self.fm.better(a.fitness, a.fitness_stderr, b.fitness, b.fitness_stderr)

    @property
    def best(self) -> Program | None:
        return self.programs.get(self.best_id) if self.best_id else None

    def evaluated(self) -> list[Program]:
        return sorted((p for p in self.programs.values() if p.status == "evaluated"),
                      key=lambda p: p.eval_seq if p.eval_seq is not None else 0)

    def count(self, *statuses: str) -> int:
        return sum(1 for p in self.programs.values() if p.status in statuses)

    def find_duplicate(self, source: str) -> tuple[str, str | None]:
        h = blocks_hash(source)
        return h, self.hash_index.get(h)

    # ------------------------------------------------------------------ features
    def compute_features(self, p: Program, scores: dict[str, Score]) -> tuple[float, ...] | None:
        vec = []
        for f in self.cfg.features:
            if f.source == "builtin:complexity":
                vec.append(complexity(p.source, self.is_python))
            elif f.source == "builtin:length":
                vec.append(length(p.source))
            else:
                name = f.score_name
                if name not in scores:
                    if name not in self._reported_missing:
                        self._reported_missing.add(name)
                        self._event("config_error", message=f"Feature {f.name!r}: Score {name!r} not reported",
                                    program_id=p.id)
                    return None
                vec.append(scores[name].value)
        return tuple(vec)

    # ------------------------------------------------------------------ inserting
    def insert(self, p: Program) -> None:
        """Record a new Program (seed, queued Child, invalid or duplicate)."""
        self.programs[p.id] = p
        if p.status not in ("invalid", "duplicate") and p.blocks_hash:
            self.hash_index.setdefault(p.blocks_hash, p.id)
        self._save(p)

    def set_status(self, p: Program, status: str, reason: str | None = None) -> None:
        p.status = status
        if reason is not None:
            p.failure_reason = reason
        self._save(p)

    def record_stage_result(self, p: Program, r) -> None:
        p.stage_results.append(r)
        if self.store:
            self.store.save_stage_result(p.id, r)

    def _score_program(self, p: Program) -> None:
        scores = p.scores
        p.fitness, p.fitness_stderr = self.fm.fitness(scores)
        if p.id == self.seed_id:
            p.speedup = 1.0
        else:
            p.speedup = self.fm.speedup(scores, p.fitness, self.seed_scores, self.seed_fitness)
        p.features = self.compute_features(p, scores)

    def finish_seed(self, p: Program) -> None:
        self.seed_id = p.id
        self._score_program(p)   # may raise FitnessError: the caller aborts the Run
        self.seed_scores = p.scores
        self.seed_fitness = p.fitness
        p.status = "evaluated"
        p.eval_seq = 0
        self._save(p)
        if p.features is not None:
            self.space.add(p.features)
        for isl in self.islands:
            isl.members.append(p.id)
            if self.store:
                self.store.add_member(isl.id, p.id, "seed")
            self.place(isl, p)
        self.best_id = p.id
        if self.store:
            self.store.set_meta("best_id", p.id)

    def finish(self, p: Program) -> FinishOutcome:
        """A Child passed every Stage: compute Fitness and place it (§6.6)."""
        out = FinishOutcome()
        try:
            self._score_program(p)
        except FitnessError as e:
            self.set_status(p, "failed", str(e))
            return out
        p.status = "evaluated"
        p.eval_seq = len(self.space.values) if p.features is not None else -1
        self._save(p)
        isl = self.islands[p.island_id]
        if p.id not in isl.members:
            isl.members.append(p.id)
            if self.store:
                self.store.add_member(isl.id, p.id, "child")
        self._event("program_evaluated", program_id=p.id, island=isl.id, fitness=p.fitness,
                    speedup=p.speedup, features=p.features)

        if p.features is not None:
            if self.space.add(p.features):
                self.rebuild_grids()
                self._event("intervals_recomputed", cuts=self.space.cuts)
                out.new_elite = p.id in isl.grid.values()
            else:
                out.new_elite = self.place(isl, p)
        if out.new_elite:
            self._event("new_elite", program_id=p.id, island=isl.id,
                        niche=self.space.niche_of(p.features), fitness=p.fitness)

        best = self.best
        if best is None or self.is_better(p, best):
            self._set_best(p)
            out.new_best = True

        rv = self.cfg.raw["reevaluation"]
        if (rv["enabled"] and rv["runs"] > 0 and p.max_attempt == 1
                and any(s.reevaluate for s in self.cfg.stages)):
            top = [e.id for e in self.elites(isl)[: rv["top_k"]]]
            out.reevaluate = p.id in top

        isl.eval_count += 1
        self.total_evals += 1
        self.maybe_migrate(isl)
        self.maybe_reset()
        return out

    def _set_best(self, p: Program) -> None:
        self.best_id = p.id
        self.last_new_best_eval = self.total_evals + 1
        if self.store:
            self.store.set_meta("best_id", p.id)
        self._event("new_best", program_id=p.id, fitness=p.fitness, speedup=p.speedup)

    def recompute_best(self) -> None:
        best = None
        for p in self.evaluated():
            if best is None or self.is_better(p, best):
                best = p
        if best and best.id != self.best_id:
            self._set_best(best)

    # ------------------------------------------------------------------ grids
    def place(self, isl: Island, p: Program) -> bool:
        if p.status != "evaluated" or p.features is None:
            return False
        niche = self.space.niche_of(p.features)
        cur = isl.grid.get(niche)
        if cur is None or (cur != p.id and self.wins(p, self.programs[cur])):
            isl.grid[niche] = p.id
            return True
        return False

    def rebuild_grid(self, isl: Island) -> None:
        isl.grid.clear()
        for pid in isl.members:
            self.place(isl, self.programs[pid])

    def rebuild_grids(self) -> None:
        for isl in self.islands:
            self.rebuild_grid(isl)

    def elites(self, isl: Island) -> list[Program]:
        return sorted((self.programs[i] for i in set(isl.grid.values())),
                      key=lambda p: (-p.fitness, p.id))

    def niche_of(self, p: Program) -> tuple[int, ...] | None:
        return self.space.niche_of(p.features) if p.features is not None else None

    # ------------------------------------------------------------------ re-evaluation
    def replace_after_reevaluation(self, p: Program) -> None:
        old = p.fitness
        self._score_program(p)
        if p.features is not None and 0 <= (p.eval_seq or 0) < len(self.space.values):
            self.space.values[p.eval_seq] = p.features
        self._save(p)
        self.rebuild_grids()
        self.recompute_best()
        self._event("reevaluated", program_id=p.id, old_fitness=old, fitness=p.fitness,
                    fitness_stderr=p.fitness_stderr)

    def fail_after_reevaluation(self, p: Program, reason: str) -> None:
        self.set_status(p, "failed", reason)
        for isl in self.islands:
            if p.id in isl.grid.values():
                self.rebuild_grid(isl)
        if self.best_id == p.id:
            self.best_id = None
            self.recompute_best()

    # ------------------------------------------------------------------ migration / resets
    def maybe_migrate(self, isl: Island) -> None:
        n = len(self.islands)
        interval = self.cfg.raw["islands"]["migration_interval"]
        if n < 2 or isl.eval_count % interval != 0:
            return
        self.migrate(isl.id, (isl.id + 1) % n, self.cfg.raw["islands"]["migrants"])

    def migrate(self, src: int, dst: int, k: int) -> list[str]:
        moved = []
        d = self.islands[dst]
        for e in self.elites(self.islands[src])[:k]:
            if e.id in d.members:
                continue
            d.members.append(e.id)
            if self.store:
                self.store.add_member(dst, e.id, "migration")
                self.store.add_migration(e.id, src, dst)
            self.place(d, e)
            moved.append(e.id)
            self._event("migration", program_id=e.id, from_island=src, to_island=dst)
        return moved

    def maybe_reset(self) -> None:
        interval = self.cfg.raw["islands"]["reset_interval"]
        if not interval or len(self.islands) < 2 or self.total_evals % interval != 0:
            return
        self.reset_islands()

    def island_best(self, isl: Island) -> Program | None:
        el = self.elites(isl)
        return el[0] if el else None

    def reset_islands(self) -> list[int]:
        def key(isl):
            b = self.island_best(isl)
            return b.fitness if b else -math.inf
        ranked = sorted(self.islands, key=key)           # worst first
        n_reset = len(self.islands) // 2
        losers, survivors = ranked[:n_reset], ranked[n_reset:]
        for isl in losers:
            donor = self.rng.choice(survivors)
            b = self.island_best(donor)
            isl.members.clear()
            isl.grid.clear()
            if self.store:
                self.store.clear_island(isl.id)
            if b is not None:
                isl.members.append(b.id)
                if self.store:
                    self.store.add_member(isl.id, b.id, "reset")
                self.place(isl, b)
            self._event("island_reset", island=isl.id, donor_island=donor.id,
                        program_id=b.id if b else None)
        return [i.id for i in losers]

    # ------------------------------------------------------------------ loading
    @classmethod
    def load(cls, cfg: RunConfig, store: RunStore, fitness: FitnessModel, rng: random.Random) -> "ProgramDatabase":
        db = cls(cfg, store, fitness, rng)
        progs = store.load_programs()
        db.seed_id = store.get_meta("seed_id")
        for p in progs:
            db.programs[p.id] = p
            if p.status not in ("invalid", "duplicate") and p.blocks_hash:
                db.hash_index.setdefault(p.blocks_hash, p.id)
            db.next_iteration = max(db.next_iteration, p.iteration + 1)
        seed = db.programs[db.seed_id]
        db.seed_scores = seed.scores
        db.seed_fitness = seed.fitness
        ev = sorted((p for p in progs if p.status == "evaluated" and p.features is not None
                     and p.eval_seq is not None and p.eval_seq >= 0), key=lambda p: p.eval_seq)
        # failed-after-re-evaluation Programs keep their slot in the Feature history
        hist = sorted((p for p in progs if p.eval_seq is not None and p.eval_seq >= 0 and p.features is not None),
                      key=lambda p: p.eval_seq)
        db.space.values = [p.features for p in hist]
        db.space.recompute()
        for island_id, pid, _via in store.load_members():
            if island_id < len(db.islands) and pid in db.programs:
                db.islands[island_id].members.append(pid)
        db.rebuild_grids()
        for p in ev:
            if p.id != db.seed_id and p.island_id is not None:
                db.islands[p.island_id].eval_count += 1
                db.total_evals += 1
        db.best_id = store.get_meta("best_id") or db.seed_id
        db.last_new_best_eval = store.get_meta("last_new_best_eval", 0)
        return db
