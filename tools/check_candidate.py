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
    manifest = json.loads((ROOT / "data/manifest.json").read_text())
    keys = ev.resolve_keys(cfg, "train", manifest)
    quick = cfg.get("quick", QUICK)
    if not a.all:
        keys = [k for k in keys if k[0] in quick or k[2] in quick]
    src = Path(a.candidate).read_text()
    errs = ev.lint(src, cfg.get("forbid"))
    if errs:
        print("FAIL lint:\n" + "\n".join(errs)); return
    with tempfile.TemporaryDirectory() as td:
        exe = Path(td) / "gbrun"
        ok, msg = ev.build(Path(a.candidate), exe)
        if not ok:
            print("FAIL build:\n" + msg); return
        ratio_of = {}
        for key, sp, n in keys:
            inst = manifest["splits"][sp][n]
            b = base[key]
            to = max(cfg.get("timeout_factor", 3) * b["seconds"], cfg.get("timeout_min_s", 2.0)) if cfg.get("timeout_factor") else cfg.get("timeout_s", 60)
            status, st, why = ev.run_instance(exe, ROOT / inst["file"], to)
            if status != "ok":
                print(f"FAIL {key}: {status}: {why}"); return
            if st["out_sha256"] != inst["ref_sha256"]:
                print(f"FAIL {key}: wrong Gröbner basis ({st['out_size']} elements, reference {inst['ref_size']})"); return
            if cfg.get("metric") == "work":
                r = (st["field_ops"] + st.get("mono_ops", 0)) / (b["field_ops"] + b.get("mono_ops", 0))
            else:
                r = st["field_ops"] / b["field_ops"]
            ratio_of[key] = r
            print(f"  {key:<26} {'work' if cfg.get('metric') == 'work' else 'ops'} x{r:.3f}  {st['seconds']:.3f}s (baseline {b['seconds']:.3f}s)")
    groups = cfg.get("groups") or {"all": list(ratio_of)}
    gm = {g: ev.gmean([ratio_of[k] for k in ks if k in ratio_of]) for g, ks in groups.items()}
    gm = {g: v for g, v in gm.items() if v == v}
    print(f"PASS on {len(keys)} instances; ops ratio {ev.gmean(list(gm.values())):.4f} "
          f"(group means: {', '.join(f'{g} {v:.4f}' for g, v in gm.items())})")


if __name__ == "__main__":
    main()
