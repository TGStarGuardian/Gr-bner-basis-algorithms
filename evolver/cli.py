"""Command-line interface (spec §2, §18)."""

from __future__ import annotations

import argparse
import asyncio
import difflib
import json
import random
import sys
import tempfile
from pathlib import Path

from .config import ConfigError, load_config
from .llm import AnthropicClient, FakeLLMClient, LLMError, SubagentClient, load_dotenv


def _client(cfg, args):
    if getattr(args, "fake_llm", None):
        return FakeLLMClient.from_file(args.fake_llm, cfg.models)
    if getattr(args, "subagent_queue", None):
        return SubagentClient(args.subagent_queue)
    load_dotenv(Path.cwd(), cfg.problem_dir, Path(__file__).resolve().parent.parent)
    return AnthropicClient(cfg.models)


def _overrides(args) -> dict:
    return {"max_cost_usd": getattr(args, "max_cost_usd", None),
            "max_evaluations": getattr(args, "max_evaluations", None),
            "max_wall_clock_h": getattr(args, "max_wall_clock_h", None)}


async def _drive(ctl, dashboard: bool) -> str:
    dash_task = None
    if dashboard:
        from .dashboard import Dashboard
        dash_task = asyncio.create_task(Dashboard(ctl).run())
    else:
        def log(rec):
            if rec["type"] in ("stage_started", "proposal_requested"):
                return
            brief = {k: v for k, v in rec.items() if k not in ("ts", "type", "cuts")}
            print(f"{rec['ts'][11:19]} {rec['type']:<20} {json.dumps(brief, default=str)[:160]}", flush=True)
        ctl.store.event_listeners.append(log)
    try:
        return await ctl.run()
    finally:
        if dash_task:
            dash_task.cancel()
            try:
                await dash_task
            except asyncio.CancelledError:
                pass


def _finish_run(ctl, status: str) -> int:
    from .report import status_text, write_report
    ctl.store.close()
    path = write_report(ctl.run_dir)
    print()
    print(status_text(ctl.run_dir))
    print(f"Report: {path}")
    print(f"Best:   {ctl.run_dir / 'best'}")
    if ctl.fatal:
        print(f"Run stopped: {ctl.fatal}", file=sys.stderr)
        return 1
    return 0


def cmd_run(args) -> int:
    from .controller import Controller, SeedFailed
    cfg = load_config(args.problem)
    for w in cfg.warnings:
        print(f"warning: {w}", file=sys.stderr)
    client = _client(cfg, args)
    ctl = Controller.create(cfg, Path(args.runs_dir), client, _overrides(args))
    print(f"Run directory: {ctl.run_dir}")
    try:
        status = asyncio.run(_drive(ctl, not args.no_dashboard))
    except SeedFailed as e:
        ctl.store.set_run_status("failed")
        ctl.store.event("run_stopped", status="failed", reason=str(e))
        ctl.store.close()
        print(f"error: {e}", file=sys.stderr)
        return 1
    return _finish_run(ctl, status)


def cmd_resume(args) -> int:
    from .controller import Controller
    run_dir = Path(args.run_dir)
    cfg, _ = Controller.load_locked_config(run_dir)
    client = _client(cfg, args)
    ctl = Controller.resume(run_dir, client, _overrides(args), force=args.force)
    status = asyncio.run(_drive(ctl, not args.no_dashboard))
    return _finish_run(ctl, status)


def cmd_check(args) -> int:
    from .controller import Controller, SeedFailed
    from .prompt import PromptBuilder, CHARS_PER_TOKEN
    from .sampler import SampleContext
    cfg = load_config(args.problem)
    print(f"Config OK: problem {cfg.raw['problem']['name']!r}, {len(cfg.stages)} Stages, "
          f"{len(cfg.features)} Features, {len(cfg.models)} models")
    for w in cfg.warnings:
        print(f"warning: {w}")
    with tempfile.TemporaryDirectory(prefix="evolver-check-") as tmp:
        cfg.raw["problem"]["seed"] = cfg.raw["problem"]["seed"] or 0
        ctl = Controller.create(cfg, Path(tmp), FakeLLMClient(), {})
        ok = True
        try:
            seed = asyncio.run(_seed_only(ctl))
        except SeedFailed as e:
            print(f"FAIL: {e}")
            ctl.store.close()
            return 1
        print("\nSeed passed every Stage:")
        for r in seed.stage_results:
            print(f"  {r.stage:<16} {r.duration_s:7.2f} s")
        print("Scores:")
        for n, s in sorted(seed.scores.items()):
            extra = f" ± {s.stderr:.4g}" if s.stderr is not None else ""
            print(f"  {n:<20} {s.value:.6g}{extra}")
        print(f"Fitness: {seed.fitness:.6g}")
        reported = set(seed.scores)
        fs = cfg.raw["fitness"]["score"]
        if fs and fs not in reported:
            print(f"FAIL: Fitness Score {fs!r} is not reported by any Stage")
            ok = False
        for f in cfg.features:
            if f.score_name and f.score_name not in reported:
                print(f"FAIL: Feature {f.name!r} needs Score {f.score_name!r}, which no Stage reports")
                ok = False
        if seed.features is not None:
            print("Features: " + ", ".join(f"{f.name} = {v:.6g}" for f, v in zip(cfg.features, seed.features)))
        pb = PromptBuilder(cfg, random.Random(0))
        prompt = pb.render(SampleContext(seed, [seed, seed], None, "check"))
        in_tok = len(prompt.system + prompt.user) / CHARS_PER_TOKEN
        out_tok = min(2000, cfg.raw["llm"]["max_output_tokens"])
        wsum = sum(m.weight for m in cfg.models)
        est = sum(m.weight / wsum * m.cost(int(in_tok), out_tok) for m in cfg.models)
        print(f"Projected cost per Proposal: ~${est:.4f} (≈{in_tok:.0f} input tokens, ~{out_tok} output tokens)")
        print(f"Projected cost for {cfg.raw['budget']['max_evaluations']} evaluations: "
              f"~${est * cfg.raw['budget']['max_evaluations']:.2f} (cap ${cfg.raw['budget']['max_cost_usd']})")
        ctl.store.close()
    return 0 if ok else 1


async def _seed_only(ctl):
    import asyncio as _a
    ctl._changed = _a.Event()
    return await ctl.evaluate_seed()


def cmd_status(args) -> int:
    from .report import status_text
    print(status_text(Path(args.run_dir)))
    return 0


def cmd_best(args) -> int:
    from .store import connect
    run_dir = Path(args.run_dir)
    conn = connect(run_dir / "run.sqlite", readonly=True)
    meta = {r["key"]: json.loads(r["value"]) for r in conn.execute("SELECT * FROM run_meta")}
    best = conn.execute("SELECT * FROM program WHERE id=?", (meta["best_id"],)).fetchone()
    if args.diff:
        seed = conn.execute("SELECT * FROM program WHERE id=?", (meta["seed_id"],)).fetchone()
        text = "".join(difflib.unified_diff(seed["source"].splitlines(True), best["source"].splitlines(True),
                                            "seed", f"best ({best['id']})"))
    else:
        text = best["source"]
    if args.out:
        Path(args.out).write_text(text)
        print(f"wrote {args.out} (Program {best['id']}, fitness {best['fitness']:.6g}, "
              f"speedup {best['speedup'] or 0:.3f}×)")
    else:
        sys.stdout.write(text)
    return 0


def cmd_report(args) -> int:
    from .report import write_report
    print(write_report(Path(args.run_dir)))
    return 0


INIT_TOML = '''# Evolver Problem configuration. See docs/spec.md §3.3 and §14 for every key.
[problem]
name = "{name}"
description = """
Compute the sum of squares of the integers 0..n-1. Optimize for speed.
"""
source = "src/solution.py"
# background = ["background/notes.md"]
# seed = 1234

[fitness]
score = "time_ms"          # a Score reported by a Stage...
direction = "minimize"     # ...and whether lower or higher is better
margin = 0.02              # a Child must beat an Elite by >= 2 %
z = 2.0

[[features]]               # 1 to 3 Features keep the population diverse
name = "complexity"
source = "builtin:complexity"

[[stages]]
name = "evaluate"
command = "python3 stages/evaluate.py"
timeout_s = 60
pass_if = ["time_ms < 10000"]

[islands]
count = 2

[[models]]
id = "claude-haiku-5-5"
weight = 1.0
input_usd_per_mtok = 1.0       # set your provider's current prices
output_usd_per_mtok = 5.0

[budget]
max_evaluations = 50
max_cost_usd = 2.0
'''

INIT_SEED = '''# The Seed. Only the region between the markers is evolved.

# EVOLVE-BLOCK-START solve
def solve(n):
    total = 0
    for i in range(n):
        total += i * i
    return total
# EVOLVE-BLOCK-END
'''

INIT_STAGE = '''"""Example Stage: check correctness and time the Program. Writes the result JSON (spec §3.4)."""
import importlib.util, json, os, statistics, time

spec = importlib.util.spec_from_file_location("solution", os.environ["EVOLVER_PROGRAM"])
mod = importlib.util.module_from_spec(spec)
result = {"passed": False}
try:
    spec.loader.exec_module(mod)
    for n in (0, 1, 5, 1000):
        want = sum(i * i for i in range(n))
        got = mod.solve(n)
        if got != want:
            raise AssertionError(f"solve({n}) = {got}, expected {want}")
    samples = []
    for _ in range(5):
        t = time.perf_counter()
        mod.solve(200_000)
        samples.append((time.perf_counter() - t) * 1000)
    result = {"passed": True, "scores": {"time_ms": {"samples": samples}},
              "feedback": f"median {statistics.median(samples):.3f} ms"}
except Exception as e:  # report failures as Feedback
    result = {"passed": False, "feedback": f"{type(e).__name__}: {e}"}
with open(os.environ["EVOLVER_RESULT"], "w") as f:
    json.dump(result, f)
'''


def cmd_init(args) -> int:
    d = Path(args.dir)
    if d.exists() and any(d.iterdir()):
        print(f"error: {d} exists and is not empty", file=sys.stderr)
        return 1
    (d / "src").mkdir(parents=True, exist_ok=True)
    (d / "stages").mkdir(exist_ok=True)
    (d / "background").mkdir(exist_ok=True)
    name = "".join(c if c.isalnum() or c in "-_" else "-" for c in d.resolve().name) or "problem"
    (d / "problem.toml").write_text(INIT_TOML.format(name=name))
    (d / "src" / "solution.py").write_text(INIT_SEED)
    (d / "stages" / "evaluate.py").write_text(INIT_STAGE)
    print(f"Created Problem skeleton in {d}. Next: edit problem.toml, then `evolver check {d}`.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="evolver", description="Evolve code for speed with an LLM.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def budget_flags(p):
        p.add_argument("--max-cost-usd", type=float)
        p.add_argument("--max-evaluations", type=int)
        p.add_argument("--max-wall-clock-h", type=float)
        p.add_argument("--no-dashboard", action="store_true")
        p.add_argument("--fake-llm", metavar="FILE",
                       help="use scripted responses from a JSON file instead of a real model (testing)")
        p.add_argument("--subagent-queue", metavar="DIR",
                       help="hand prompts to external agents through DIR/pending and DIR/done (no API calls)")

    p = sub.add_parser("init", help="create a Problem skeleton")
    p.add_argument("dir")
    p.set_defaults(fn=cmd_init)
    p = sub.add_parser("check", help="validate config and run the Seed through every Stage")
    p.add_argument("problem")
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("run", help="start a Run")
    p.add_argument("problem")
    p.add_argument("--runs-dir", default="runs")
    budget_flags(p)
    p.set_defaults(fn=cmd_run)
    p = sub.add_parser("resume", help="continue a stopped or crashed Run")
    p.add_argument("run_dir")
    p.add_argument("--force", action="store_true")
    budget_flags(p)
    p.set_defaults(fn=cmd_resume)
    p = sub.add_parser("status", help="one-shot summary of a Run")
    p.add_argument("run_dir")
    p.set_defaults(fn=cmd_status)
    p = sub.add_parser("best", help="print or export the best Program")
    p.add_argument("run_dir")
    p.add_argument("--out")
    p.add_argument("--diff", action="store_true")
    p.set_defaults(fn=cmd_best)
    p = sub.add_parser("report", help="write report.html")
    p.add_argument("run_dir")
    p.set_defaults(fn=cmd_report)
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except ConfigError as e:
        print(f"config error: {e}", file=sys.stderr)
        return 2
    except LLMError as e:
        print(f"LLM error: {e}", file=sys.stderr)
        return 1
