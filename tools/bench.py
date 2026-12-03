"""Run several compiled programs on a set of dataset instances and record correctness, field
operations and time (CSV). Used for ablations and for the held-out test splits.

    python3 tools/bench.py --out results.csv --timeout 300 --splits test_od2,test_od  prog1.bin prog2.bin ...
    python3 tools/bench.py ... --keys validation_od2:pts_n8_m10_k4,train:katsura7 ...

A program that fails or times out on an instance is recorded with status != ok; a wrong basis is
recorded as status WRONG (never silently dropped).
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path

ROOT = Path(os.environ.get("GB_ROOT", Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT / "problems/common"))
import evaluate as ev  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("programs", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--timeout", type=float, default=300.0)
    ap.add_argument("--splits", default="")
    ap.add_argument("--keys", default="")
    a = ap.parse_args()
    man = json.loads((ROOT / "data/manifest.json").read_text())["splits"]
    keys = [k for k in a.keys.split(",") if k]
    for sp in [s for s in a.splits.split(",") if s]:
        keys += [f"{sp}:{n}" for n in sorted(man[sp])]
    done = set()
    if Path(a.out).exists():                       # resume
        with open(a.out) as f:
            done = {(r["program"], r["instance"]) for r in csv.DictReader(f)}
    new = not Path(a.out).exists()
    with open(a.out, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["program", "instance", "status", "field_ops", "seconds", "zero_reductions", "pairs_processed"])
        for key in keys:
            sp, n = key.split(":")
            inst = man[sp][n]
            for prog in a.programs:
                name = Path(prog).stem
                if (name, key) in done:
                    continue
                status, st, why = ev.run_instance(Path(prog), ROOT / inst["file"], a.timeout)
                if status == "ok" and st["out_sha256"] != inst["ref_sha256"]:
                    status = "WRONG"
                w.writerow([name, key, status, st["field_ops"] if st else "", st["seconds"] if st else "",
                            st["zero_reductions"] if st else "", st["pairs_processed"] if st else ""])
                f.flush()
                print(name, key, status, st["field_ops"] if st else why, flush=True)


if __name__ == "__main__":
    main()
