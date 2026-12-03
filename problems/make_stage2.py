"""Stage 2 (overdetermined focus): write the Problems and record their baselines.

    GB_ROOT=$PWD python3 problems/make_stage2.py

groebner-sig-od   Seed and baseline: checkpoint-1 best signature program (block "regular prefix +
                  Schreyer excess" order with regular tail reduction).
groebner-free-od  Seed: checkpoint-1 best whole-algorithm program; extra Seeds: the next three plus
                  Buchberger. Baseline: Buchberger (the track C reference).
Fitness weighs two groups equally: square/underdetermined systems and overdetermined systems.
Checkpoint-1 programs are read from private/ckpt1/top/ (kept out of the public repository).
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "problems/common"))
sys.path.insert(0, str(ROOT / "problems"))
import evaluate as ev  # noqa: E402
from make_problems import toml  # noqa: E402

TOP = ROOT / "private/ckpt1/top"
MAN = json.loads((ROOT / "data/manifest.json").read_text())
OD_TRAIN = [f"train_od:{n}" for n in sorted(MAN["splits"]["train_od"])]
OD_VALID = [f"validation_od:{n}" for n in sorted(MAN["splits"]["validation_od"])]
MINRANK_TRAIN = ["train:minrank_m4_r2_k4", "train:minrank_m5_r3_k4"]

STAGE2_NOTES = """# Stage 2: overdetermined systems

Checkpoint 1 found one idea with no prior description in the literature (bounded search):
a signature module order that keeps position-over-term for the first min(#generators, #variables)
generators and puts every surplus generator of an overdetermined system into one final block
ordered by the Schreyer order (compare t*lm(f_i), then i). It is a valid module monomial order, so
the signature correctness proofs apply. Everything else found so far is known: regular tail
reduction (Eder–Faugère survey, M5GB), F5C-style reduced lower layers (Eder–Perry), sparsest or
fill-aware reducer choice (slimgb), degree/Schreyer orders d-pot and lt-pot.

Stage 2 trains on two equally weighted groups: the square/underdetermined systems of stage 1 and
overdetermined systems: planted random quadratic systems (n variables, 1.2n to 2n equations, one
common root) and MinRank minors. Measured fact: on the planted quadratic systems, plain Buchberger
currently beats every signature program, by up to 30x; signature programs win on MinRank. Closing
that gap while keeping the square-system gains is the goal. Useful directions: which generators
form the regular prefix and in what order; when an extra generator should join the prefix instead
of the Schreyer block; detecting non-regularity or degree falls early; how the excess block's order
interacts with the syzygy and rewrite criteria; cheap detection of linear relations among inputs.
Every idea must stay correct for every input and be explainable mathematically.
"""


def write_problem(name, description, main_src: Path, extra: list[Path], notes, islands, features,
                  eval_cfg, max_evals):
    d = ROOT / "problems" / name
    for sub in ("src", "background"):
        shutil.rmtree(d / sub, ignore_errors=True)
    (d / "src").mkdir(parents=True, exist_ok=True)
    (d / "background").mkdir(exist_ok=True)
    srcs = [main_src] + extra
    names = []
    for s in srcs:
        shutil.copy(s, d / "src" / s.name.replace("groebner-", ""))
        names.append(s.name.replace("groebner-", ""))
    for s in eval_cfg.get("seeds", []):
        shutil.copy(ROOT / "engine/algos" / Path(s).name, d / "src" / Path(s).name)
    shutil.copy(ROOT / "problems/common/background-engine.md", d / "background/engine.md")
    (d / "background/track.md").write_text(notes)
    shutil.copy(ROOT / "problems/common/prompt.j2", d / "prompt.j2")
    (d / "eval.json").write_text(json.dumps(eval_cfg, indent=1))
    (d / "problem.toml").write_text(toml(name, description, f"src/{names[0]}",
                                         ["background/engine.md", "background/track.md"],
                                         [f"src/{n}" for n in names[1:]], islands, features, max_evals))
    return d


def baseline(prob: Path, src: Path, split: str, timeout: float) -> dict:
    cfg = json.loads((prob / "eval.json").read_text())
    out = {}
    with tempfile.TemporaryDirectory() as td:
        exe = Path(td) / "gbrun"
        ok, msg = ev.build(src, exe)
        assert ok, msg
        for key, sp, n in ev.resolve_keys(cfg, split, MAN):
            inst = MAN["splits"][sp][n]
            status, st, why = ev.run_instance(exe, ROOT / inst["file"], timeout)
            if status == "ok":
                assert st["out_sha256"] == inst["ref_sha256"], f"{src.name} wrong on {key}"
                out[key] = {k: st[k] for k in ("field_ops", "mono_ops", "seconds", "pairs_processed", "zero_reductions", "matrix_cells") if k in st}
            else:
                out[key] = None
            print(f"  {prob.name:<18} {split:<10} {key:<30} {status} {st['seconds'] if st else why}", flush=True)
    (prob / f"baseline_{split}.json").write_text(json.dumps(out, indent=1))
    return out


def main():
    gen_train = [f"train:{n}" for n in sorted(MAN["splits"]["train"]) if f"train:{n}" not in MINRANK_TRAIN]
    sig = write_problem(
        "groebner-sig-od",
        "Improve a signature-based Gröbner basis algorithm over GF(p), grevlex, so that it needs fewer field "
        "operations on overdetermined systems while keeping its gains on square and underdetermined ones, "
        "and stays correct for every input.",
        TOP / "groebner-strategy-sig_p00016.cpp", [], STAGE2_NOTES, 4,
        [("complexity", "builtin:complexity"), ("od_ratio", "score:ops_ratio_od")],
        {"instances": gen_train + MINRANK_TRAIN + OD_TRAIN,
         "groups": {"general": gen_train, "od": MINRANK_TRAIN + OD_TRAIN},
         "validation": [f"validation:{n}" for n in sorted(MAN["splits"]["validation"])] + OD_VALID,
         "quick": ["katsura5", "eco7", "noon4", "cp_d3_n4", "minrank_m4_r2_k4", "mq_n6_m9", "mq_n7_m11"],
         "timeout_factor": 3.0, "timeout_min_s": 2.0}, 90)
    free_gen = [f"train:{n}" for n in json.loads((ROOT / "problems/common/free_instances.json").read_text())
                if f"train:{n}" not in MINRANK_TRAIN]
    seeds = ["buchberger.cpp", "lazard.cpp", "gvw.cpp", "janet.cpp", "m4gb.cpp"]
    free = write_problem(
        "groebner-free-od",
        "Invent a Gröbner basis algorithm over GF(p), grevlex, that is correct for every input, needs fewer "
        "field operations than the known algorithms on overdetermined as well as square systems, and is "
        "genuinely different from them.",
        TOP / "groebner-free_p00031.cpp",
        [TOP / "groebner-free_p00025.cpp", TOP / "groebner-free_p00032.cpp", TOP / "groebner-free_p00030.cpp",
         ROOT / "engine/algos/buchberger.cpp"], STAGE2_NOTES, 5,
        [("seed_distance", "score:seed_distance"), ("od_ratio", "score:ops_ratio_od")],
        {"instances": free_gen + MINRANK_TRAIN + OD_TRAIN,
         "groups": {"general": free_gen, "od": MINRANK_TRAIN + OD_TRAIN},
         "validation": [f"validation:{n}" for n in sorted(MAN["splits"]["validation"])] + OD_VALID,
         "quick": ["katsura5", "eco7", "noon4", "cp_d3_n4", "minrank_m4_r2_k4", "mq_n6_m9", "mq_n7_m11"],
         "timeout_s": 30.0, "seeds": [f"src/{s}" for s in seeds]}, 70)
    if "--no-baselines" in sys.argv:
        return
    baseline(sig, sig / "src/strategy-sig_p00016.cpp", "train", 600)
    baseline(sig, sig / "src/strategy-sig_p00016.cpp", "validation", 600)
    baseline(free, ROOT / "engine/algos/buchberger.cpp", "train", 600)
    baseline(free, ROOT / "engine/algos/buchberger.cpp", "validation", 600)


if __name__ == "__main__":
    main()
