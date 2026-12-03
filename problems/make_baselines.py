"""Record Seed baselines (the denominators of ops_ratio) and the track C instance subset.

    GB_ROOT=$PWD python3 problems/make_baselines.py

1. Times all five track C Seeds on the training set and keeps the instances every Seed finishes in
   at most FREE_LIMIT_S seconds (problems/common/free_instances.json): the slow Seeds (Lazard, Janet)
   must be able to enter their Islands.
2. Regenerates the Problem directories (make_problems.py).
3. Runs each Problem's main Seed on its training instances and on the validation split, writing
   baseline_train.json and baseline_validation.json.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "problems/common"))
sys.path.insert(0, str(ROOT / "problems"))
import evaluate as ev  # noqa: E402

FREE_LIMIT_S = 15.0
FREE_SEEDS = ["buchberger.cpp", "lazard.cpp", "gvw.cpp", "janet.cpp", "m4gb.cpp"]


def run_all(src: Path, names: list[str], split: str, timeout: float) -> dict:
    man = json.loads((ROOT / "data/manifest.json").read_text())["splits"][split]
    out = {}
    with tempfile.TemporaryDirectory() as td:
        exe = Path(td) / "gbrun"
        ok, msg = ev.build(src, exe)
        assert ok, msg
        for n in names:
            status, st, why = ev.run_instance(exe, ROOT / man[n]["file"], timeout)
            if status == "ok":
                assert st["out_sha256"] == man[n]["ref_sha256"], f"{src.name} wrong on {n}"
                out[n] = {k: st[k] for k in ("field_ops", "seconds", "pairs_processed", "zero_reductions", "matrix_cells")}
            else:
                out[n] = None
            print(f"  {src.name:<16} {split:<10} {n:<18} {status} {st['seconds'] if st else why}", flush=True)
    return out


def main():
    man = json.loads((ROOT / "data/manifest.json").read_text())["splits"]
    train = sorted(man["train"])
    if "--keep-subset" not in sys.argv:
        times = {s: run_all(ROOT / "engine/algos" / s, train, "train", 60.0) for s in FREE_SEEDS}
        free = [n for n in train if all(times[s][n] and times[s][n]["seconds"] <= FREE_LIMIT_S for s in FREE_SEEDS)]
        (ROOT / "problems/common/free_instances.json").write_text(json.dumps(free, indent=1))
        print("track C instances:", free)

    import make_problems
    make_problems.main()

    for prob, seed in [("groebner-strategy-sig", "sig.cpp"), ("groebner-strategy-f4", "f4.cpp"),
                       ("groebner-free", "buchberger.cpp")]:
        d = ROOT / "problems" / prob
        cfg = json.loads((d / "eval.json").read_text())
        b = run_all(d / "src" / seed, cfg["instances"], "train", 600.0)
        assert all(b.values()), f"{prob}: seed failed on {[k for k, v in b.items() if not v]}"
        (d / "baseline_train.json").write_text(json.dumps(b, indent=1))
        v = run_all(d / "src" / seed, sorted(man["validation"]), "validation", 300.0)
        (d / "baseline_validation.json").write_text(json.dumps(v, indent=1))


if __name__ == "__main__":
    main()
