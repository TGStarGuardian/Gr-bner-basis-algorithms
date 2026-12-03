"""Write the three Problem directories from the engine seeds and shared templates.

    python3 problems/make_problems.py          # (re)creates problems/groebner-*/ (not baselines)
    python3 problems/make_baselines.py         # then runs each main Seed to record its baseline

Every file in the Problem directories is generated from here, so this script is the single source.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ALG = ROOT / "engine/algos"
COMMON = ROOT / "problems/common"
TRAIN = json.loads((ROOT / "data/manifest.json").read_text())["splits"]["train"]

SIG_NOTES = """# Track A, signature-based framework

The Seed is a GVW/sGB-style signature algorithm. Labelled polynomials (signature, polynomial);
J-pairs are processed one signature at a time; for each signature the canonical rewriter's multiple
is reduced by *regular* top reductions (reducer signature strictly smaller). Results reducing to zero
become syzygy signatures; Koszul syzygies are added as elements arrive.

Evolve blocks: `module_order` (sig_less), `rewriter` (choose_rewriter), `pair_order` (pair_before),
`reduction` (find_reducer / regular_reduce).

Known correctness conditions (Eder–Faugère survey, JSC 2017): sig_less must be a module monomial order
compatible with multiplication (a < b implies t·a < t·b); the classical proof processes J-pairs in
increasing signature order; any rewrite order works if it is a total order on the candidates that is
used consistently; reductions must be regular (or singular reductions must be handled specially).
Breaking these can still be correct on many inputs; the Evaluator checks every result.

Already published (so not new by themselves): position-over-term, term-over-position, the Schreyer
order (compare t·lm(f_i) first), degree-compatible POT; rewrite orders "latest added" and "minimal
leading monomial" (GVW) and "ratio" sig/lm (Roune–Stillman); signature F4 batching (F5 matrix version).
Fewer field operations come from fewer and cheaper reductions: fewer J-pairs surviving the criteria,
reductions to zero avoided, reducers chosen so that the result stays sparse, tail reductions that pay
for themselves.
"""

F4_NOTES = """# Track A, F4 framework

The Seed is F4 with Gebauer–Möller pair updates: each round selects pairs, builds the matrix of their
multiples, adds reducer rows by symbolic preprocessing, eliminates, and adds the new rows' polynomials
to the basis.

Evolve blocks: `select_pairs` (which pending pairs go into this round), `choose_reducer` (which basis
element reduces a monomial in symbolic preprocessing), `row_order` (order in which non-pivot rows are
reduced; reduced rows become pivots), `after_round` (optional post-processing of new elements).

Already published (so not new by themselves): the normal strategy (all pairs of minimal lcm degree),
sugar strategy, limiting the number of pairs per round, choosing the reducer with the fewest terms or
the most recently added, interreduction of new elements. Learned pair selection in Buchberger's
algorithm (Peifer et al. 2020 and follow-ups) is also published. Field operations in F4 come from
the elimination: fewer rows, sparser reducers and fewer zero rows mean less work.
"""

FREE_NOTES = """# Track C, a new algorithm

The whole of `groebner()` is one Evolve block: any algorithm is allowed as long as it returns a
Gröbner basis of the input ideal (the driver reduces it). The run starts from five different Seeds on
different Islands: Buchberger with Gebauer–Möller and sugar (the reference for ops_ratio), Lazard/XL
Macaulay elimination, GVW (signatures), Janet involutive completion, and an M4GB-style reductor cache.

The aim is a new kind of algorithm, not a re-tuned copy of a known one: a feature measures distance
from all five Seeds and keeps unusual lineages alive. Combining ideas across families (for example
signatures with a reductor cache, or involutive division inside a matrix algorithm) is welcome if the
result is still correct for every input and does fewer field operations.
"""


def toml(name, description, source, background, extra_seeds, islands, features, max_evals):
    feats = "\n".join(f'[[features]]\nname = "{n}"\nsource = "{s}"\n' for n, s in features)
    xs = ", ".join(f'"{x}"' for x in extra_seeds)
    bg = ", ".join(f'"{b}"' for b in background)
    return f'''[problem]
name = "{name}"
description = """
{description.strip()}
"""
source = "{source}"
background = [{bg}]
extra_seeds = [{xs}]
seed = 2026

[fitness]
score = "ops_ratio"
direction = "minimize"
margin = 0.01
z = 0.0

{feats}
[resources]
cpu = 2

[[stages]]
name = "evaluate"
command = "python3 \\"$GB_ROOT/problems/common/evaluate.py\\" --problem \\"$GB_ROOT/problems/{name}\\""
timeout_s = 1800
resources = {{ cpu = 1 }}

[islands]
count = {islands}
migration_interval = 12
migrants = 1
reset_interval = 0

[sampling]
exploit = 0.6
explore = 0.3
global_top = 0.1
global_top_k = 4
inspirations_top = 2
inspirations_distant = 1
include_failed_sibling = true

[proposals]
full_rewrite_rate = 0.15
full_rewrite_below_lines = 40

[[models]]
id = "subagent"
weight = 1.0
input_usd_per_mtok = 0.0
output_usd_per_mtok = 0.0

[llm]
max_concurrent_calls = 4
max_output_tokens = 32000

[budget]
max_evaluations = {max_evals}
max_cost_usd = 1.0             # proposals come from subagents and cost $0 here; 0 would stop at once
max_wall_clock_h = 0

[reevaluation]
enabled = false

[isolation]
backend = "subprocess"
'''


def make(name, description, main_seed, extra, notes, islands, features, eval_cfg, max_evals):
    d = ROOT / "problems" / name
    if d.exists():
        for sub in ("src", "background"):
            shutil.rmtree(d / sub, ignore_errors=True)
    (d / "src").mkdir(parents=True, exist_ok=True)
    (d / "background").mkdir(exist_ok=True)
    for s in [main_seed] + extra:
        shutil.copy(ALG / s, d / "src" / s)
    shutil.copy(COMMON / "background-engine.md", d / "background/engine.md")
    (d / "background/track.md").write_text(notes)
    shutil.copy(COMMON / "prompt.j2", d / "prompt.j2")
    (d / "eval.json").write_text(json.dumps(eval_cfg, indent=1))
    (d / "problem.toml").write_text(toml(name, description, f"src/{main_seed}",
                                         ["background/engine.md", "background/track.md"],
                                         [f"src/{x}" for x in extra], islands, features, max_evals))


def main():
    train_all = sorted(TRAIN)
    track_a_eval = {"instances": train_all, "timeout_factor": 3.0, "timeout_min_s": 2.0}
    make("groebner-strategy-sig",
         "Improve the strategy of a signature-based Gröbner basis algorithm over GF(p), grevlex, so that it "
         "needs fewer field operations on every input while staying correct.",
         "sig.cpp", [], SIG_NOTES, 4,
         [("complexity", "builtin:complexity"), ("zero_ratio", "score:zero_ratio")], track_a_eval, 80)
    make("groebner-strategy-f4",
         "Improve the strategy of the F4 Gröbner basis algorithm over GF(p), grevlex, so that it needs "
         "fewer field operations on every input while staying correct.",
         "f4.cpp", [], F4_NOTES, 4,
         [("complexity", "builtin:complexity"), ("zero_ratio", "score:zero_ratio")], track_a_eval, 70)
    seeds = ["buchberger.cpp", "lazard.cpp", "gvw.cpp", "janet.cpp", "m4gb.cpp"]
    free_instances = json.loads((ROOT / "problems/common/free_instances.json").read_text())
    make("groebner-free",
         "Invent a Gröbner basis algorithm over GF(p), grevlex, that is correct for every input, needs fewer "
         "field operations than the known algorithms, and is genuinely different from them.",
         "buchberger.cpp", seeds[1:], FREE_NOTES, 5,
         [("seed_distance", "score:seed_distance"), ("complexity", "builtin:complexity")],
         {"instances": free_instances, "timeout_s": 60.0, "seeds": [f"src/{s}" for s in seeds]}, 100)


if __name__ == "__main__":
    main()
