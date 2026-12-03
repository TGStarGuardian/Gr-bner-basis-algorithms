"""Stage 2c: cut the bookkeeping (monomial) work of the stage-2b algorithm without losing its
field-operation gains. Fitness = total work = field operations + monomial operations (comparisons,
divisibility tests, lcms; counted in the fixed core), relative to Buchberger.

    GB_ROOT=$PWD python3 problems/make_stage2c.py

Motivation: the stage-2b best does 0.17x Buchberger's field operations on Cyclic-7 but 2.65x its
monomial work, and does not finish Cyclic-8 in 30 minutes (Buchberger: 143 s). Training adds
validation Cyclic-7 (moved out of validation for this stage). Reimer stays held out.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "problems"))
from make_stage2 import MAN, MINRANK_TRAIN, baseline, write_problem  # noqa: E402

NOTES = """# Stage 2c: total work, not just field operations

The current program (stage 2b best) is: incremental signature completion over a reduced lower layer,
per-degree blocks for overdetermined inputs after linear echelonisation, and a hand-over to
Buchberger at the first degree fall with certified pair skipping (pairs whose signatures lie
strictly below the cut). It does few field operations, but a lot of monomial bookkeeping:
profiling Cyclic-7 shows 54% of the time in the reducer-cost estimate (`la_cost`, which calls
`any_div` and scans all of B and G for every tail term) and 39% in the Buchberger-phase pair update
(quadratic chain-criterion loops). On Cyclic-7 it does 0.17x Buchberger's field operations but 2.65x
its monomial operations; Cyclic-8 does not finish in 30 minutes.

Fitness is now TOTAL work: field operations + monomial operations (EVERY operation on Mon is counted
by the fixed core: cmp / < / ==, hashing, divides, lcm, products, quotients, coprime, var_mon;
std::map, hash maps and sorting on monomials count too). Direct access to
exponent arrays (`.e[...]`) is forbidden so that monomial work cannot bypass the counter; use
divides, quo, lcm, cmp, coprime, var_mon and `deg`.

Good directions: cheaper reducer selection (e.g. cache divisors, index basis elements by leading
monomial, divisibility masks built through the API, drop the look-ahead cost when it does not pay);
indexing syzygy signatures by position; cheaper Gebauer–Möller updates; avoiding repeated scans.
The certified pair skipping and the hand-over must stay (they carry the field-operation gains).
"""


def main():
    free_gen = [f"train:{n}" for n in json.loads((ROOT / "problems/common/free_instances.json").read_text())
                if f"train:{n}" not in MINRANK_TRAIN] + ["train:cyclic6", "validation:cyclic7"]
    free_gen = sorted(set(free_gen))
    od = MINRANK_TRAIN + ["train_od:minrank_m5_r3_k5", "train_od:minrank_m6_r4_k4b"] + \
        [f"train_od2:{n}" for n in sorted(MAN["splits"]["train_od2"])]
    seeds = ["buchberger.cpp", "lazard.cpp", "gvw.cpp", "janet.cpp", "m4gb.cpp"]
    abl = ROOT / "private/ablation"
    prob = write_problem(
        "groebner-free-2c",
        "Reduce the total work (field operations plus monomial operations) of a correct Gröbner basis "
        "algorithm over GF(p), grevlex, on square and overdetermined systems, keeping its signature "
        "hand-over design.",
        abl / "full.cpp", [abl / "no_tailinter.cpp", ROOT / "private/ckpt1/top/groebner-free_p00031.cpp"],
        NOTES, 3,
        [("mono_ratio", "score:mono_ratio"), ("od_ratio", "score:ops_ratio_od")],
        {"instances": free_gen + od, "groups": {"general": free_gen, "od": od},
         "validation": [f"validation:{n}" for n in sorted(MAN["splits"]["validation"]) if n != "cyclic7"]
                       + ["validation_od:minrank_m7_r5_k4"]
                       + [f"validation_od2:{n}" for n in sorted(MAN["splits"]["validation_od2"])],
         "quick": ["katsura5", "eco7", "cyclic6", "noon4", "minrank_m4_r2_k4", "pts_n6_m9_k6", "line_n6_m9"],
         "metric": "work", "timeout_s": 60.0, "seeds": [f"src/{s}" for s in seeds],
         "forbid": [[r"\.\s*e\s*\[", "direct exponent access (use divides/quo/lcm/cmp so monomial work is counted)"]]},
        24)
    if "--no-baselines" in sys.argv:
        return
    baseline(prob, ROOT / "engine/algos/buchberger.cpp", "train", 600)
    baseline(prob, ROOT / "engine/algos/buchberger.cpp", "validation", 600)


if __name__ == "__main__":
    main()
