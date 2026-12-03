"""The Controller: owns a Run (spec §4, §5, §9, §11.3)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import random
import shlex
import shutil
import signal
import tomllib
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from . import __version__, tomlw
from .blocks import blocks_hash
from .budget import BudgetTracker
from .config import ConfigError, RunConfig, build_config, resolve
from .database import ProgramDatabase
from .fitness import FitnessError, FitnessModel
from .llm import LLMClient, LLMError, LLMRequest, ModelRouter, complete_with_retry
from .program import Program
from .prompt import PromptBuilder
from .proposal import ProposalError, apply_proposal
from .resources import ResourcePool
from .sampler import Sampler
from .stages import DockerRunner, LLMJudgeRunner, StageContext, SubprocessRunner
from .store import RunStore


class SeedFailed(Exception):
    pass


class RunAborted(Exception):
    pass


PAUSE_AFTER_FAILURES = 10


def file_hashes(cfg: RunConfig) -> dict[str, str]:
    """Hashes of the files Stage commands, judge rubrics and the fitness function refer to."""
    paths: set[str] = set()
    for st in cfg.stages:
        if st.command:
            try:
                toks = shlex.split(st.command)
            except ValueError:
                toks = st.command.split()
            for t in toks:
                if (cfg.problem_dir / t).is_file():
                    paths.add(t)
        if st.rubric:
            paths.add(st.rubric)
    if cfg.raw["fitness"]["function"]:
        paths.add(cfg.raw["fitness"]["function"].split(":", 1)[0])
    return {p: hashlib.sha256((cfg.problem_dir / p).read_bytes()).hexdigest() for p in sorted(paths)}


class Controller:
    def __init__(self, cfg: RunConfig, run_dir: Path, client: LLMClient, store: RunStore,
                 db: ProgramDatabase, rng: random.Random, budget: BudgetTracker):
        self.cfg = cfg
        self.run_dir = run_dir
        self.client = client
        self.store = store
        self.db = db
        self.rng = rng
        self.budget = budget
        self.sampler = Sampler(db, rng)
        self.prompts = PromptBuilder(cfg, rng)
        self.router = ModelRouter(cfg.models, rng)
        self.pool = ResourcePool(cfg.resources)
        self.cmd_runner = DockerRunner(cfg) if cfg.raw["isolation"]["backend"] == "docker" else SubprocessRunner()
        self.judge_runner = LLMJudgeRunner(cfg, client, on_call=self._record_judge_call)
        self.max_pending = cfg.max_pending_children()
        self.ext = cfg.source_path.suffix
        # control state
        self.stopping = False          # no new Proposals
        self.interrupted = False       # first Ctrl-C: also cancel queued Children, stop after current Stage
        self.hard_stop = False         # second Ctrl-C: kill running Stages
        self.stop_reason: str | None = None
        self.fatal: str | None = None
        self.paused = False
        self.consecutive_failures = 0
        self.in_flight = 0
        self.rr = 0
        self.eval_tasks: dict[str, asyncio.Task] = {}
        self.worker_tasks: list[asyncio.Task] = []
        self._changed: asyncio.Event | None = None
        self._probe_lock: asyncio.Lock | None = None
        self._written_best: str | None = None
        self.running_stages: dict[str, str] = {}   # program_id -> stage name
        # tunables (tests shrink these)
        self.pause_retry_s = 60.0
        self.backoff_base_s = 1.0
        self.on_tick: Callable[[], None] | None = None

    # ================================================================ creation / resume
    @classmethod
    def create(cls, cfg: RunConfig, runs_dir: Path, client: LLMClient,
               overrides: dict | None = None) -> "Controller":
        raw = cfg.raw
        for k, v in (overrides or {}).items():
            if v is not None:
                raw["budget"][k] = v
        seed = raw["problem"]["seed"]
        if seed is None:
            seed = random.SystemRandom().randrange(2**31)
            raw["problem"]["seed"] = seed
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        runs_dir = Path(runs_dir).resolve()
        run_dir = runs_dir / f"{raw['problem']['name']}-{stamp}"
        n = 1
        while run_dir.exists():
            n += 1
            run_dir = runs_dir / f"{raw['problem']['name']}-{stamp}-{n}"
        (run_dir / "programs").mkdir(parents=True)
        (run_dir / "best").mkdir()
        rng = random.Random(seed)
        prompts = PromptBuilder(cfg, rng)
        lock = {**raw, "lock": {
            "problem_dir": str(cfg.problem_dir), "runs_dir": str(runs_dir), "random_seed": seed,
            "evolver_version": __version__, "template_hash": prompts.template_hash,
            "file_hashes": file_hashes(cfg)}}
        lock_text = tomlw.dumps(lock)
        (run_dir / "config.lock.toml").write_text(lock_text)
        store = RunStore(run_dir)
        store.create_run(run_dir.name, raw["problem"]["name"], lock_text, seed, __version__)
        db = ProgramDatabase(cfg, store, FitnessModel(cfg), rng)
        ctl = cls(cfg, run_dir, client, store, db, rng, BudgetTracker(raw["budget"]))
        ctl.runs_dir = runs_dir
        ctl.is_new = True
        return ctl

    @staticmethod
    def load_locked_config(run_dir: Path) -> tuple[RunConfig, dict]:
        data = tomllib.loads((run_dir / "config.lock.toml").read_text())
        lock = data.pop("lock")
        pdir = Path(lock["problem_dir"])
        if not pdir.is_dir():
            raise ConfigError(f"Problem directory {pdir} no longer exists")
        cfg = build_config(pdir, resolve(data))
        return cfg, lock

    @classmethod
    def resume(cls, run_dir: Path, client: LLMClient, overrides: dict | None = None,
               force: bool = False) -> "Controller":
        run_dir = Path(run_dir).resolve()
        cfg, lock = cls.load_locked_config(run_dir)
        current = file_hashes(cfg)
        changed = [p for p, h in lock.get("file_hashes", {}).items() if current.get(p) != h]
        if changed and not force:
            raise ConfigError(f"Stage files changed since the Run started: {', '.join(changed)} "
                              f"(use --force to resume anyway)")
        for k, v in (overrides or {}).items():
            if v is not None:
                cfg.raw["budget"][k] = v
        if overrides:
            (run_dir / "config.lock.toml").write_text(tomlw.dumps({**cfg.raw, "lock": lock}))
        store = RunStore(run_dir)
        n_prog = store.conn.execute("SELECT COUNT(*) FROM program").fetchone()[0]
        rng = random.Random(lock["random_seed"] * 1_000_003 + n_prog)
        db = ProgramDatabase.load(cfg, store, FitnessModel(cfg), rng)
        started = sum(1 for p in db.programs.values()
                      if p.id != db.seed_id and any(r.attempt == 1 for r in p.stage_results))
        budget = BudgetTracker(cfg.raw["budget"], evaluations=started, cost=store.total_cost(),
                               elapsed_s=store.get_meta("elapsed_s", 0.0))
        ctl = cls(cfg, run_dir, client, store, db, rng, budget)
        ctl.runs_dir = Path(lock.get("runs_dir", run_dir.parent))
        ctl.is_new = False
        ctl._written_best = None
        return ctl

    # ================================================================ small helpers
    def _poke(self) -> None:
        if self._changed is not None:
            self._changed.set()
        if self.on_tick:
            self.on_tick()

    async def _wait_until(self, pred: Callable[[], bool]) -> None:
        while not pred():
            self._changed.clear()
            await self._changed.wait()

    def pending(self) -> int:
        return self.db.count("queued", "evaluating")

    def prog_dir(self, pid: str) -> Path:
        return self.run_dir / "programs" / pid

    def _write_program_files(self, p: Program, prompt_text: str | None = None) -> None:
        d = self.prog_dir(p.id)
        (d / "stages").mkdir(parents=True, exist_ok=True)
        (d / f"source{self.ext}").write_text(p.source)
        if p.proposal_text is not None:
            (d / "proposal.txt").write_text(p.proposal_text)
        if prompt_text is not None:
            (d / "prompt.txt").write_text(prompt_text)

    def _workdir(self, p: Program) -> tuple[Path, Path]:
        work = self.prog_dir(p.id) / "work"
        src_rel = self.cfg.raw["problem"]["source"]
        if not work.exists():
            pdir = self.cfg.problem_dir
            runs_dir = getattr(self, "runs_dir", None)

            def ignore(d, names):
                dpath = Path(d)
                out = set()
                for n in names:
                    full = dpath / n
                    if dpath == pdir and n in ("background", "runs"):
                        out.add(n)
                    elif full.is_dir() and ((full / "run.sqlite").exists() or (runs_dir and full == runs_dir)):
                        out.add(n)
                    elif full.is_dir() and full == self.run_dir:
                        out.add(n)
                return out
            shutil.copytree(pdir, work, ignore=ignore, symlinks=True)
        target = work / src_rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(p.source)
        return work, target

    def _cleanup(self, p: Program) -> None:
        if not self.cfg.raw["isolation"]["keep_workdirs"]:
            shutil.rmtree(self.prog_dir(p.id) / "work", ignore_errors=True)

    def _update_best_file(self) -> None:
        b = self.db.best
        if b and b.id != self._written_best:
            (self.run_dir / "best" / f"source{self.ext}").write_text(b.source)
            self._written_best = b.id
            self.store.set_meta("last_new_best_eval", self.db.last_new_best_eval)

    def _record_judge_call(self, pid, model_id, resp, error) -> None:
        if resp is not None:
            self.budget.record_call(resp.cost_usd)
            self.store.add_llm_call(pid, model_id, resp.input_tokens, resp.output_tokens, resp.cached_tokens,
                                    resp.cost_usd, resp.latency_s, None, "judge")
        else:
            self.store.add_llm_call(pid, model_id, 0, 0, 0, 0.0, 0.0, error, "judge")

    # ================================================================ stages
    async def _run_stage(self, p: Program, stage, attempt: int, work: Path, prog_file: Path):
        seed_scores = self.run_dir / "seed_scores.json"
        ctx = StageContext(p, stage, attempt, work, prog_file, self.prog_dir(p.id) / "stages",
                           seed_scores if (p.id != self.db.seed_id and seed_scores.exists()) else None)
        runner = self.judge_runner if stage.kind == "llm_judge" else self.cmd_runner
        self.store.event("stage_started", program_id=p.id, stage=stage.name, attempt=attempt)
        self.running_stages[p.id] = stage.name
        try:
            res = await runner.run(ctx)
        finally:
            self.running_stages.pop(p.id, None)
        self.db.record_stage_result(p, res)
        self.store.event("stage_finished", program_id=p.id, stage=stage.name, attempt=attempt,
                         passed=res.passed, duration_s=round(res.duration_s, 3),
                         feedback=res.feedback[-300:] if not res.passed else None)
        return res

    async def evaluate_seed(self) -> Program:
        pid, it = self.db.new_id()
        src = self.cfg.seed_source
        p = Program(id=pid, parent_id=None, island_id=None, status="evaluating", source=src,
                    blocks_hash=blocks_hash(src), iteration=it)
        self.db.insert(p)
        self.store.set_meta("seed_id", pid)
        self._write_program_files(p)
        work, prog_file = self._workdir(p)
        for st in self.cfg.stages:
            async with self.pool.hold(st.resources or {"local": 1}):
                res = await self._run_stage(p, st, 1, work, prog_file)
            if not res.passed:
                self.db.set_status(p, "failed", f"{st.name}: {res.feedback}")
                raise SeedFailed(f"the Seed failed Stage {st.name!r}:\n{res.feedback}")
        try:
            self.db.finish_seed(p)
        except FitnessError as e:
            self.db.set_status(p, "failed", str(e))
            raise SeedFailed(str(e)) from e
        self._cleanup(p)
        (self.run_dir / "seed_scores.json").write_text(
            json.dumps({k: s.to_json() for k, s in p.scores.items()}, indent=1))
        self._update_best_file()
        self.store.event("program_evaluated", program_id=p.id, island=None, fitness=p.fitness,
                         speedup=1.0, features=p.features, seed=True)
        return p

    def plant_extra_seeds(self) -> None:
        """Multi-seed extension: evaluate each extra Seed as a Child of the main Seed on Island i+1.

        The main Seed stays the reference for speedups; extra Seeds that pass every Stage join their
        Island like any Child, so each Island can start from a different algorithm.
        """
        n = len(self.db.islands)
        for i, src in enumerate(self.cfg.extra_seed_sources):
            pid, it = self.db.new_id()
            h, dup = self.db.find_duplicate(src)
            p = Program(id=pid, parent_id=self.db.seed_id, island_id=(i + 1) % n, status="queued",
                        source=src, blocks_hash=h, iteration=it, rationale="extra seed")
            self.db.insert(p)
            self._write_program_files(p)
            self.store.event("extra_seed_planted", program_id=pid, island=(i + 1) % n)
            self._spawn_eval(p)

    async def _evaluate(self, p: Program) -> None:
        stages = self.cfg.stages
        done = p.passed_stages(1)
        start = 0
        while start < len(stages) and stages[start].name in done:
            start += 1
        work = prog_file = None
        try:
            for st in stages[start:]:
                if self.interrupted:
                    if p.status == "queued":
                        self.db.set_status(p, "cancelled", "Run stopped before evaluation")
                    return
                async with self.pool.hold(st.resources or {"local": 1}):
                    if self.interrupted and p.status == "queued":
                        self.db.set_status(p, "cancelled", "Run stopped before evaluation")
                        return
                    if work is None:
                        work, prog_file = self._workdir(p)
                    if p.status == "queued":
                        if not any(r.attempt == 1 for r in p.stage_results):
                            self.budget.record_evaluation()
                        self.db.set_status(p, "evaluating")
                        self._poke()
                    res = await self._run_stage(p, st, 1, work, prog_file)
                if not res.passed:
                    self.db.set_status(p, "failed", f"{st.name}: {res.feedback[:500]}")
                    self.db.total_evals  # failures do not advance Migration counters (§6.6)
                    self._cleanup(p)
                    return
            if p.status == "queued":   # resumed after all Stages had passed
                self.db.set_status(p, "evaluating")
            outcome = self.db.finish(p)
            self._update_best_file()
            if outcome.reevaluate:
                await self._reevaluate(p, work, prog_file)
            self._cleanup(p)
        except asyncio.CancelledError:
            if p.status == "queued" and not self.hard_stop:
                self.db.set_status(p, "cancelled", "Run stopped before evaluation")
            # an `evaluating` Program is left as is: it returns to `queued` on resume
        finally:
            self.store.set_meta("elapsed_s", self.budget.elapsed_s)
            self._poke()

    async def _reevaluate(self, p: Program, work: Path | None, prog_file: Path | None) -> None:
        rv_stages = [s for s in self.cfg.stages if s.reevaluate]
        if work is None:
            work, prog_file = self._workdir(p)
        for _ in range(self.cfg.raw["reevaluation"]["runs"]):
            attempt = p.max_attempt + 1
            for st in rv_stages:
                if self.interrupted:
                    return
                async with self.pool.hold(st.resources or {"local": 1}):
                    res = await self._run_stage(p, st, attempt, work, prog_file)
                if not res.passed:
                    self.db.fail_after_reevaluation(p, f"re-evaluation {attempt}, {st.name}: {res.feedback[:500]}")
                    self.store.event("reevaluated", program_id=p.id, failed=True, stage=st.name)
                    self._update_best_file()
                    return
        try:
            self.db.replace_after_reevaluation(p)
        except FitnessError as e:
            self.db.fail_after_reevaluation(p, str(e))
        self._update_best_file()

    # ================================================================ proposals
    def _budget_state(self) -> tuple[str | None, bool]:
        """(reason, final): final=False means 'wait, in-flight Proposals may still come back invalid'."""
        best = self.db.best
        since = max(0, self.db.total_evals - self.db.last_new_best_eval + 1) if self.db.last_new_best_eval else self.db.total_evals
        queued = self.db.count("queued")
        reason = self.budget.exhausted(best.fitness if best else None, since,
                                       committed=self.budget.evaluations + queued)
        if reason:
            return reason, True
        if self.budget.evaluations + queued + self.in_flight >= self.budget.max_evaluations:
            return "waiting for in-flight Proposals", False
        return None, False

    def request_stop(self, reason: str, event: str = "budget_reached") -> None:
        if not self.stopping:
            self.stopping = True
            self.stop_reason = reason
            self.store.event(event, reason=reason)
        self._poke()

    async def _worker(self, wid: int) -> None:
        while not self.stopping:
            await asyncio.sleep(0)   # always yield, so Stage tasks are never starved by fast Proposals
            reason, final = self._budget_state()
            if reason and final:
                self.request_stop(reason)
                break
            if reason:
                self._changed.clear()
                await self._changed.wait()
                continue
            await self._wait_until(lambda: self.stopping or self.pending() < self.max_pending)
            if self.stopping:
                break
            if self._budget_state()[0]:
                continue    # others proposed while we waited: re-check before committing (no await below)
            if self.paused:
                async with self._probe_lock:
                    if self.paused and not self.stopping:
                        try:
                            await asyncio.wait_for(self._wait_until(lambda: self.stopping), self.pause_retry_s)
                        except asyncio.TimeoutError:
                            pass
                        if not self.stopping:
                            await self._propose()
                continue
            await self._propose()

    async def _propose(self) -> None:
        self.in_flight += 1
        try:
            island = self.rr % len(self.db.islands)
            self.rr += 1
            ctx = self.sampler.sample(island)
            prompt = self.prompts.render(ctx)
            model = self.router.pick()
            self.store.event("proposal_requested", island=island, parent_id=ctx.parent.id, model=model,
                             policy=ctx.policy, format=prompt.output_format)
            req = LLMRequest(model, prompt.system, prompt.user, self.cfg.raw["llm"]["max_output_tokens"],
                             self.cfg.raw["llm"]["temperature"])
            try:
                resp = await complete_with_retry(self.client, req, base_delay=self.backoff_base_s)
            except LLMError as e:
                self.store.add_llm_call(None, model, 0, 0, 0, 0.0, 0.0, str(e)[:1000])
                self.store.event("llm_error", model=model, kind=e.kind, error=str(e)[:500])
                if e.kind == "auth":
                    self.fatal = str(e)
                    self.request_stop(f"LLM authentication error: {e}", "run_stopped")
                    return
                self.consecutive_failures += 1
                if self.consecutive_failures >= PAUSE_AFTER_FAILURES and not self.paused:
                    self.paused = True
                    self.store.event("run_paused", consecutive_failures=self.consecutive_failures)
                return
            self.consecutive_failures = 0
            if self.paused:
                self.paused = False
                self.store.event("run_unpaused")
            self.budget.record_call(resp.cost_usd)
            pid, it = self.db.new_id()
            self.store.event("proposal_received", program_id=pid, model=model, cost_usd=resp.cost_usd,
                             output_tokens=resp.output_tokens)
            parent = ctx.parent
            child = Program(id=pid, parent_id=parent.id, island_id=island, status="queued", source=parent.source,
                            proposal_text=resp.text, proposal_format=prompt.output_format, model_id=model,
                            template_version=prompt.template_version, iteration=it)
            try:
                applied = apply_proposal(parent.source, resp.text)
                child.source = applied.source
                child.rationale = applied.rationale
                child.proposal_format = applied.format
                h, dup = self.db.find_duplicate(applied.source)
                child.blocks_hash = h
                if dup is not None:
                    child.status = "duplicate"
                    child.failure_reason = f"same Evolve blocks as {dup}"
            except ProposalError as e:
                child.status = "invalid"
                child.failure_reason = str(e)
            self.db.insert(child)
            self.store.add_llm_call(pid, model, resp.input_tokens, resp.output_tokens, resp.cached_tokens,
                                    resp.cost_usd, resp.latency_s, None)
            self.store.add_inspirations(pid, [p.id for p in ctx.inspirations]
                                        + ([ctx.failed_sibling.id] if ctx.failed_sibling else []))
            self._write_program_files(child, prompt.text)
            if child.status == "invalid":
                self.store.event("child_invalid", program_id=pid, reason=child.failure_reason)
            elif child.status == "duplicate":
                self.store.event("child_duplicate", program_id=pid, reason=child.failure_reason)
            else:
                self._spawn_eval(child)
        finally:
            self.in_flight -= 1
            self._poke()

    def _spawn_eval(self, p: Program) -> None:
        t = asyncio.create_task(self._evaluate(p))
        self.eval_tasks[p.id] = t
        t.add_done_callback(lambda _t, pid=p.id: self.eval_tasks.pop(pid, None))

    # ================================================================ signals
    def on_sigint(self) -> None:
        if not self.interrupted:
            self.interrupted = True
            self.request_stop("interrupted (Ctrl-C)", "run_stopped")
            for pid, t in list(self.eval_tasks.items()):
                if self.db.programs[pid].status == "queued":
                    t.cancel()
        else:
            self.hard_stop = True
            for t in list(self.eval_tasks.values()) + self.worker_tasks:
                t.cancel()
        self._poke()

    # ================================================================ main
    async def run(self, install_signals: bool = True) -> str:
        self._changed = asyncio.Event()
        self._probe_lock = asyncio.Lock()
        loop = asyncio.get_running_loop()
        if install_signals:
            try:
                loop.add_signal_handler(signal.SIGINT, self.on_sigint)
                loop.add_signal_handler(signal.SIGTERM, self.on_sigint)
            except (NotImplementedError, RuntimeError):
                install_signals = False
        try:
            if self.is_new:
                self.store.event("run_started", run_id=self.run_dir.name, seed=self.cfg.raw["problem"]["seed"])
                for w in self.cfg.warnings:
                    self.store.event("warning", message=w)
                await self.evaluate_seed()
                self.plant_extra_seeds()
            else:
                self.store.set_run_status("running")
                self.store.event("run_resumed", evaluations=self.budget.evaluations, cost_usd=self.budget.cost)
                self._update_best_file()
                for p in sorted(self.db.programs.values(), key=lambda p: p.iteration):
                    if p.status in ("queued", "evaluating") and p.id != self.db.seed_id:
                        p.status = "queued"
                        self.db.set_status(p, "queued")
                        self._spawn_eval(p)
            self.worker_tasks = [asyncio.create_task(self._worker(i))
                                 for i in range(self.cfg.raw["llm"]["max_concurrent_calls"])]
            results = await asyncio.gather(*self.worker_tasks, return_exceptions=True)
            while self.eval_tasks:
                results += await asyncio.gather(*list(self.eval_tasks.values()), return_exceptions=True)
            errors = [r for r in results if isinstance(r, BaseException) and not isinstance(r, asyncio.CancelledError)]
            if errors:
                import traceback
                tb = "".join(traceback.format_exception(errors[0]))
                self.fatal = f"internal error: {errors[0]!r}"
                self.store.event("internal_error", error=repr(errors[0]), traceback=tb[-4000:])
                self.stop_reason = self.fatal
        finally:
            if install_signals:
                loop.remove_signal_handler(signal.SIGINT)
                loop.remove_signal_handler(signal.SIGTERM)
            self.store.set_meta("elapsed_s", self.budget.elapsed_s)
        if self.fatal:
            status = "failed"
        elif self.interrupted:
            status = "stopped"
        else:
            status = "completed"
        self.store.set_run_status(status)
        self.store.event("run_stopped", status=status, reason=self.stop_reason,
                         evaluations=self.budget.evaluations, cost_usd=round(self.budget.cost, 6))
        return status

    # ================================================================ dashboard snapshot
    def snapshot(self) -> dict:
        db = self.db
        best = db.best
        return {
            "run_id": self.run_dir.name,
            "best_fitness": best.fitness if best else None,
            "best_speedup": best.speedup if best else None,
            "best_id": best.id if best else None,
            "evaluations": self.budget.evaluations,
            "max_evaluations": self.budget.max_evaluations,
            "cost": self.budget.cost,
            "max_cost": self.budget.max_cost,
            "elapsed_s": self.budget.elapsed_s,
            "islands": [{"id": i.id, "best": (db.island_best(i).fitness if db.island_best(i) else None),
                         "niches": len(i.grid), "members": len(i.members)} for i in db.islands],
            "resources": {r: (self.pool.used[r], self.pool.capacities[r]) for r in self.pool.capacities},
            "queued": db.count("queued"),
            "evaluating": db.count("evaluating"),
            "in_flight": self.in_flight,
            "paused": self.paused,
            "stopping": self.stopping,
            "statuses": {s: db.count(s) for s in ("evaluated", "failed", "invalid", "duplicate", "cancelled")},
        }
