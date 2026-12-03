"""Quick self-check for a proposing agent: lint, compile and run a full candidate program on a few
small training instances, before the answer is submitted.

    GB_ROOT=$PWD python3 tools/check_candidate.py --problem problems/NAME candidate.cpp [--all]

Prints PASS with field-operation ratios against the Seed, or the first failure. This is advisory:
the Evolver's own Evaluator decides.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(os.environ.get("GB_ROOT", Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT / "problems/common"))
import evaluate as ev  # noqa: E402

QUICK = ["katsura5", "cyclic5", "eco7", "noon4", "cp_d3_n4", "dense2_und_n6", "minrank_m4_r2_k4"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--problem", required=True)
    ap.add_argument("candidate")
    ap.add_argument("--all", action="store_true", help="run every training instance of the Problem")
    a = ap.parse_args()
    prob = Path(a.problem)
    cfg = json.loads((prob / "eval.json").read_text())
    base = json.loads((prob / "baseline_train.json").read_text())
    man = json.loads((ROOT / "data/manifest.json").read_text())["splits"]["train"]
    names = cfg["instances"] if a.all else [n for n in QUICK if n in cfg["instances"]]
    src = Path(a.candidate).read_text()
    errs = ev.lint(src)
    if errs:
        print("FAIL lint:\n" + "\n".join(errs)); return
    with tempfile.TemporaryDirectory() as td:
        exe = Path(td) / "gbrun"
        ok, msg = ev.build(Path(a.candidate), exe)
        if not ok:
            print("FAIL build:\n" + msg); return
        ratios = []
        for n in names:
            to = max(3 * base[n]["seconds"], 2.0) if cfg.get("timeout_factor") else cfg.get("timeout_s", 60)
            status, st, why = ev.run_instance(exe, ROOT / man[n]["file"], to)
            if status != "ok":
                print(f"FAIL {n}: {status}: {why}"); return
            if st["out_sha256"] != man[n]["ref_sha256"]:
                print(f"FAIL {n}: wrong Gröbner basis ({st['out_size']} elements, reference {man[n]['ref_size']})"); return
            r = st["field_ops"] / base[n]["field_ops"]
            ratios.append(r)
            print(f"  {n:<18} ops x{r:.3f}  {st['seconds']:.3f}s (seed {base[n]['seconds']:.3f}s)")
    print(f"PASS on {len(names)} instances; geometric-mean ops ratio {ev.gmean(ratios):.4f}")


if __name__ == "__main__":
    main()
