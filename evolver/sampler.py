"""Parent and Inspiration sampling (spec §7)."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from .database import ProgramDatabase
from .program import Program


@dataclass
class SampleContext:
    parent: Program
    inspirations: list[Program]
    failed_sibling: Program | None
    policy: str


class Sampler:
    def __init__(self, db: ProgramDatabase, rng: random.Random):
        self.db = db
        self.rng = rng
        s = db.cfg.raw["sampling"]
        self.s = s

    def _pick_policy(self) -> str:
        s = self.s
        w = [s["exploit"], s["explore"], s["global_top"]]
        return self.rng.choices(["exploit", "explore", "global_top"], weights=w)[0]

    def sample(self, island_id: int) -> SampleContext:
        db = self.db
        isl = db.islands[island_id]
        elites = db.elites(isl)
        policy = self._pick_policy()
        if not elites:
            # nothing placed (e.g. missing Feature Scores): fall back to the best evaluated member
            members = [db.programs[m] for m in isl.members if db.programs[m].status == "evaluated"]
            parent = max(members, key=lambda p: p.fitness) if members else db.programs[db.seed_id]
            policy = "fallback"
        elif policy == "exploit":
            m = len(elites)
            ranks = [1.0 - i / (m - 1) if m > 1 else 1.0 for i in range(m)]
            weights = [math.exp(r / self.s["temperature"]) for r in ranks]
            parent = self.rng.choices(elites, weights=weights)[0]
        elif policy == "explore":
            niche = self.rng.choice(sorted(isl.grid))
            parent = db.programs[isl.grid[niche]]
        else:
            top = sorted(db.evaluated(), key=lambda p: (-p.fitness, p.id))[: self.s["global_top_k"]]
            parent = self.rng.choice(top) if top else elites[0]

        insp: list[Program] = []
        seen = {parent.id}
        for e in elites:
            if len(insp) >= self.s["inspirations_top"]:
                break
            if e.id not in seen:
                insp.append(e)
                seen.add(e.id)
        pn = db.niche_of(parent)
        if pn is not None and self.s["inspirations_distant"] > 0:
            cands = []
            for niche, pid in isl.grid.items():
                if pid in seen:
                    continue
                d = math.dist(niche, pn)
                cands.append((-d, self.rng.random(), pid))
            cands.sort()
            for _, _, pid in cands[: self.s["inspirations_distant"]]:
                insp.append(db.programs[pid])
                seen.add(pid)

        sibling = None
        if self.s["include_failed_sibling"]:
            sibs = [p for p in db.programs.values()
                    if p.parent_id == parent.id and p.status in ("failed", "invalid")]
            if sibs:
                sibling = max(sibs, key=lambda p: p.iteration)
        return SampleContext(parent, insp, sibling, policy)
