"""Checkpoint review: re-run the top programs of a Run on the validation split.

    GB_ROOT=$PWD python3 tools/validate_top.py RUN_DIR PROBLEM_DIR [--top 5] [--timeout 300] [--out FILE]

For each of the best `--top` evaluated programs (by Fitness) it reports the training ops_ratio, the
validation ops_ratio against the Seed's validation baseline (instances without a baseline are
skipped), correctness on every validation instance, and the time ratio.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(os.environ.get("GB_ROOT", Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT / "problems/common"))
import evaluate as ev  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("problem")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--timeout", type=float, default=300.0)
    ap.add_argument("--out")
    a = ap.parse_args()
    db = sqlite3.connect(Path(a.run_dir) / "run.sqlite")
    rows = db.execute("SELECT id, fitness, rationale, source FROM program WHERE status='evaluated' "
                      "ORDER BY fitness DESC LIMIT ?", (a.top,)).fetchall()
    base = json.loads((Path(a.problem) / "baseline_validation.json").read_text())
    manifest = json.loads((ROOT / "data/manifest.json").read_text())
    cfg = json.loads((Path(a.problem) / "eval.json").read_text())
    keys = ev.resolve_keys(cfg, "validation", manifest)
    report = []
    for pid, fit, rationale, src in rows:
        with tempfile.TemporaryDirectory() as td:
            prog = Path(td) / "p.cpp"; prog.write_text(src)
            exe = Path(td) / "gbrun"
            ok, msg = ev.build(prog, exe)
            res = {"id": pid, "train_ops_ratio": -fit, "rationale": (rationale or "")[:200], "instances": {}}
            if not ok:
                res["error"] = msg; report.append(res); continue
            ratios, tratios, wrong = [], [], []
            for n, sp, nm in keys:
                inst = manifest["splits"][sp][nm]
                status, st, why = ev.run_instance(exe, ROOT / inst["file"], a.timeout)
                if status != "ok":
                    res["instances"][n] = status; wrong.append(f"{n}:{status}"); continue
                if st["out_sha256"] != inst["ref_sha256"]:
                    res["instances"][n] = "WRONG"; wrong.append(f"{n}:WRONG"); continue
                b = base.get(n)
                if b:
                    r = st["field_ops"] / b["field_ops"]
                    ratios.append(r); tratios.append((st["seconds"] + 0.01) / (b["seconds"] + 0.01))
                    res["instances"][n] = round(r, 4)
                else:
                    res["instances"][n] = "ok (no baseline)"
            res.update(valid_ops_ratio=ev.gmean(ratios), valid_time_ratio=ev.gmean(tratios), failures=wrong)
        report.append(res)
        print(f"{pid}: train {-fit:.4f}  validation {res['valid_ops_ratio']:.4f}  time x{res['valid_time_ratio']:.2f}  "
              f"failures {wrong or 'none'}", flush=True)
    if a.out:
        Path(a.out).write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
