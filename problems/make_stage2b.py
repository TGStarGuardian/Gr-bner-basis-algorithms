"""Stage 2b: overdetermined systems without a single planted root (K-point and line systems,
MinRank). Track C only (the signature-track gains of stage 2a relied on single-root shortcuts).

    GB_ROOT=$PWD python3 problems/make_stage2b.py

Seed: the stage-2a track C best (incremental signature completion, per-degree overdetermined
blocks, input echelon form, Buchberger hand-over at the first degree fall), with the pair-skip cut
made strict. Extra Seeds: two stage-2a variants (same fix), the checkpoint-1 best, Buchberger.
Programs are read from private/s2b/ (kept out of the public repository).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "problems"))
from make_stage2 import MAN, MINRANK_TRAIN, baseline, write_problem  # noqa: E402

PRIV = ROOT / "private/s2b"

NOTES = """# Stage 2b: overdetermined systems without a single planted root

Training now uses overdetermined quadratic systems through K >= 2 random points and through a
random line (positive-dimensional), plus MinRank. Shortcuts that only work when the ideal is the
maximal ideal of one point (pure-power or point certificates) no longer pay; ideas must help
general overdetermined ideals.

The current program (stage 2a winner): incremental signature completion over a reduced lower layer;
overdetermined inputs are processed in per-degree blocks after linear echelonisation; at the first
degree fall inside a surplus block the computation is handed over to Buchberger (Gebauer–Möller,
sugar), skipping every S-pair whose signature lies strictly below the cut (truncated signature
basis). Literature check: F5C (Eder–Perry) for the lower layer, F5t (switch to Buchberger at a degree
bound), M-GVW / MutantXL (degree falls), M5GB (signature-bounded reduced reducers). Not found in
print: the first-fall trigger with certified pair skipping. Improvements that strengthen or simplify
that idea, or make it pay on MinRank and line systems, are the most valuable.
"""


def main():
    free_gen = [f"train:{n}" for n in json.loads((ROOT / "problems/common/free_instances.json").read_text())
                if f"train:{n}" not in MINRANK_TRAIN]
    od = MINRANK_TRAIN + ["train_od:minrank_m5_r3_k5", "train_od:minrank_m6_r4_k4b"] + \
        [f"train_od2:{n}" for n in sorted(MAN["splits"]["train_od2"])]
    seeds = ["buchberger.cpp", "lazard.cpp", "gvw.cpp", "janet.cpp", "m4gb.cpp"]
    prob = write_problem(
        "groebner-free-2b",
        "Improve a Gröbner basis algorithm over GF(p), grevlex, that is correct for every input, so that it "
        "needs fewer field operations than the known algorithms on overdetermined systems (many points, "
        "curves, MinRank) as well as on square systems.",
        PRIV / "free_seed.cpp",
        [PRIV / "free_p00018.cpp", PRIV / "free_p00023.cpp", PRIV / "free_ckpt1_p00031.cpp",
         ROOT / "engine/algos/buchberger.cpp"], NOTES, 5,
        [("seed_distance", "score:seed_distance"), ("od_ratio", "score:ops_ratio_od")],
        {"instances": free_gen + od, "groups": {"general": free_gen, "od": od},
         "validation": [f"validation:{n}" for n in sorted(MAN["splits"]["validation"])]
                       + ["validation_od:minrank_m7_r5_k4"]
                       + [f"validation_od2:{n}" for n in sorted(MAN["splits"]["validation_od2"])],
         "quick": ["katsura5", "eco7", "noon4", "cp_d3_n4", "minrank_m4_r2_k4", "pts_n6_m9_k6", "line_n6_m9"],
         "timeout_s": 30.0, "seeds": [f"src/{s}" for s in seeds]}, 45)
    if "--no-baselines" in sys.argv:
        return
    baseline(prob, ROOT / "engine/algos/buchberger.cpp", "train", 600)
    baseline(prob, ROOT / "engine/algos/buchberger.cpp", "validation", 600)


if __name__ == "__main__":
    main()
