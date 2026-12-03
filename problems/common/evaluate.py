"""Evaluator Stage for every Gröbner Problem: lint, build, correctness and work scores in one pass.

Run by Evolver as a Stage (cwd = the Program's work directory, env EVOLVER_PROGRAM / EVOLVER_RESULT);
GB_ROOT must point to the repository root. Usage inside problem.toml:

    command = "python3 $GB_ROOT/problems/common/evaluate.py --problem $GB_ROOT/problems/NAME"

Also usable by hand:  evaluate.py --problem DIR --program FILE [--split validation] [--out result.json]

Scores reported (all deterministic except time):
  ops_ratio        (with eval.json "metric": "work", the ratio uses field_ops + mono_ops, and
                   field_ratio / mono_ratio are reported separately)
                   geometric mean over instance groups of the group's geometric mean of
                   field_ops / baseline field_ops (Fitness, minimise); one group unless eval.json sets "groups"
  time_ratio       geometric mean of (seconds + 0.01) / (baseline seconds + 0.01)
  zero_ratio       reductions to zero / pairs processed, summed over instances
  pairs_ratio      geometric mean of pairs_processed / baseline
  cells_ratio      geometric mean of (matrix_cells + 1) / (baseline matrix_cells + 1)
  seed_distance    1 - max token similarity of the Evolve blocks to any Seed (track C diversity)
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import math
import os
import re
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(os.environ.get("GB_ROOT", Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(ROOT))
from evolver.blocks import parse_blocks  # noqa: E402

FORBIDDEN = [
    (r"%", "the % operator (coefficient arithmetic must go through Fp; use other index arithmetic)"),
    (r"\braw_\w*|\bRaw\b", "raw access to Fp internals"),
    (r"\bCounters\b|\bC\s*\.\s*(mul|add|inv|mono)\b|\bC\s*=[^=]", "touching the arithmetic counters"),
    (r"#\s*(include|define|pragma|undef|if)", "preprocessor directives"),
    (r"\b(asm|__asm__|memcpy|memset|memmove|reinterpret_cast|bit_cast|union)\b", "low-level memory access"),
    (r"\b(system|popen|fopen|freopen|ifstream|ofstream|fstream|getenv|exit|abort|fork|thread|async)\b",
     "I/O, processes, threads or exiting"),
    (r"\bstatic\s+Counters|\bnamespace\b", "namespaces"),
]


def strip_comments(code: str) -> str:
    code = re.sub(r"/\*.*?\*/", " ", code, flags=re.S)
    code = re.sub(r"//[^\n]*", " ", code)
    return re.sub(r'"(\\.|[^"\\])*"', '""', code)


def lint(source: str, extra: list | None = None) -> list[str]:
    errors = []
    for b in parse_blocks(source):
        code = strip_comments(b.body)
        for pat, why in FORBIDDEN + [tuple(x) for x in (extra or [])]:
            m = re.search(pat, code)
            if m:
                line = b.body[: b.body.find(m.group(0))].count("\n") + 1 if m.group(0) in b.body else "?"
                errors.append(f"block {b.name}: forbidden {why}: `{m.group(0).strip()}` (block line {line})")
    return errors


def tokens(code: str) -> list[str]:
    return re.findall(r"[A-Za-z_]\w*|\d+|\S", strip_comments(code))


def seed_distance(source: str, seed_sources: list[str]) -> float:
    mine = tokens("".join(b.body for b in parse_blocks(source)))
    best = 0.0
    for s in seed_sources:
        theirs = tokens("".join(b.body for b in parse_blocks(s)))
        best = max(best, difflib.SequenceMatcher(None, mine, theirs, autojunk=False).ratio())
    return round(1.0 - best, 4)


def build(program: Path, exe: Path) -> tuple[bool, str]:
    cmd = ["g++", "-O2", "-std=c++17", "-w", f"-I{ROOT / 'engine'}", str(ROOT / "engine/main.cpp"), str(program), "-o", str(exe)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        return False, "compile error:\n" + "\n".join(r.stderr.strip().splitlines()[-25:])
    return True, ""


def limit_memory():
    gb = 2 * 1024 ** 3
    resource.setrlimit(resource.RLIMIT_AS, (gb, gb))


def run_instance(exe: Path, ms: Path, timeout: float) -> tuple[str, dict | None, str]:
    with tempfile.TemporaryDirectory() as td:
        out, st = Path(td) / "out", Path(td) / "stats"
        t0 = time.monotonic()
        try:
            r = subprocess.run([str(exe), str(ms), str(out), str(st)], capture_output=True, text=True,
                               timeout=timeout, preexec_fn=limit_memory)
        except subprocess.TimeoutExpired:
            return "timeout", None, f"exceeded {timeout:.1f} s"
        if r.returncode != 0:
            return "crash", None, f"exit code {r.returncode} after {time.monotonic() - t0:.2f} s; stderr: {r.stderr.strip()[-300:]}"
        stats = json.loads(st.read_text())
        stats["out_sha256"] = hashlib.sha256(out.read_bytes()).hexdigest()
        stats["out_size"] = sum(1 for _ in out.open())
        return "ok", stats, ""


def gmean(xs: list[float]) -> float:
    return math.exp(sum(math.log(max(x, 1e-12)) for x in xs) / len(xs)) if xs else float("nan")


def resolve_keys(cfg: dict, split: str, manifest: dict) -> list[tuple[str, str, str]]:
    """Instance keys -> (key, split, name). Keys are "split:name" or a bare name in `split`.
    Training uses cfg["instances"]; validation uses cfg["validation"] if given, else the whole split."""
    if split == "train":
        keys = cfg["instances"]
    elif split == "validation" and cfg.get("validation"):
        keys = cfg["validation"]
    else:
        keys = sorted(manifest["splits"][split])
        keys = [f"{split}:{k}" for k in keys]
    out = []
    for k in keys:
        sp, _, nm = k.partition(":") if ":" in k else (split, "", k)
        out.append((k, sp, nm))
    return out


def evaluate(problem: Path, program: Path, split: str, timeout_override: float | None = None) -> dict:
    cfg = json.loads((problem / "eval.json").read_text())
    manifest = json.loads((ROOT / "data/manifest.json").read_text())
    keys = resolve_keys(cfg, split, manifest)
    baseline_file = problem / f"baseline_{split}.json"
    baseline = json.loads(baseline_file.read_text()) if baseline_file.exists() else None
    source = program.read_text()

    errs = lint(source, cfg.get("forbid"))
    if errs:
        return {"passed": False, "feedback": "lint failed (rules in the problem description):\n" + "\n".join(errs)}
    with tempfile.TemporaryDirectory() as td:
        exe = Path(td) / "gbrun"
        ok, msg = build(program, exe)
        if not ok:
            return {"passed": False, "feedback": msg}
        rows, ratio_of, tratios, pratios, cratios = [], {}, [], [], []
        ratio_f, ratio_m = [], []
        zeros = pairs = 0
        per = {}
        for key, sp, n in keys:
            inst = manifest["splits"][sp][n]
            ms = ROOT / inst["file"]
            b = baseline.get(key) if baseline else None
            if timeout_override:
                to = timeout_override
            elif b and cfg.get("timeout_factor"):
                to = max(cfg["timeout_factor"] * b["seconds"], cfg.get("timeout_min_s", 2.0))
            else:
                to = cfg.get("timeout_s", 60.0)
            status, st, why = run_instance(exe, ms, to)
            if status != "ok":
                return {"passed": False, "feedback": f"{key}: {status}: {why}"}
            if st["out_sha256"] != inst["ref_sha256"]:
                return {"passed": False,
                        "feedback": f"{key}: WRONG Gröbner basis (reduced basis has {st['out_size']} elements, "
                                    f"reference has {inst['ref_size']}). The algorithm must stay correct."}
            per[key] = st
            zeros += st["zero_reductions"]; pairs += st["pairs_processed"]
            if b:
                if cfg.get("metric") == "work":       # field operations + monomial operations
                    r = (st["field_ops"] + st.get("mono_ops", 0)) / max(b["field_ops"] + b.get("mono_ops", 0), 1)
                    ratio_f.append(st["field_ops"] / max(b["field_ops"], 1))
                    ratio_m.append((st.get("mono_ops", 0) + 1) / (b.get("mono_ops", 0) + 1))
                else:
                    r = st["field_ops"] / max(b["field_ops"], 1)
                ratio_of[key] = r
                tratios.append((st["seconds"] + 0.01) / (b["seconds"] + 0.01))
                pratios.append((st["pairs_processed"] + 1) / (b["pairs_processed"] + 1))
                cratios.append((st["matrix_cells"] + 1) / (b["matrix_cells"] + 1))
                rows.append(f"{key:<26} ops x{r:6.3f}  time {st['seconds']:7.3f}s (base {b['seconds']:.3f}s)  "
                            f"zero-red {st['zero_reductions']}/{st['pairs_processed']} (base {b['zero_reductions']}/{b['pairs_processed']})")
    scores = {"zero_ratio": zeros / max(pairs, 1), "total_field_ops": sum(s["field_ops"] for s in per.values())}
    if ratio_of:
        groups = cfg.get("groups") or {"all": list(ratio_of)}
        gm = {g: gmean([ratio_of[k] for k in ks if k in ratio_of]) for g, ks in groups.items()}
        gm = {g: v for g, v in gm.items() if v == v}            # drop empty groups (NaN)
        scores.update(ops_ratio=gmean(list(gm.values())), time_ratio=gmean(tratios),
                      pairs_ratio=gmean(pratios), cells_ratio=gmean(cratios))
        for g, v in gm.items():
            scores[f"ops_ratio_{g}"] = v
        if ratio_f:
            scores.update(field_ratio=gmean(ratio_f), mono_ratio=gmean(ratio_m))
    if cfg.get("seeds"):
        scores["seed_distance"] = seed_distance(source, [(problem / s).read_text() for s in cfg["seeds"]])
    grp = ", ".join(f"{k[10:]}={v:.4f}" for k, v in scores.items() if k.startswith("ops_ratio_"))
    head = (f"correct on all {len(keys)} {split} instances. ops_ratio={scores.get('ops_ratio', float('nan')):.4f} "
            f"(field operations relative to the baseline; geometric mean of the group means: {grp}; lower is better), "
            f"time_ratio={scores.get('time_ratio', float('nan')):.3f}")
    return {"passed": True, "scores": scores, "feedback": head + "\n" + "\n".join(rows), "per_instance": per}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--problem", required=True)
    ap.add_argument("--program", default=os.environ.get("EVOLVER_PROGRAM"))
    ap.add_argument("--split", default="train")
    ap.add_argument("--timeout", type=float)
    ap.add_argument("--out", default=os.environ.get("EVOLVER_RESULT"))
    a = ap.parse_args()
    res = evaluate(Path(a.problem), Path(a.program), a.split, a.timeout)
    if a.out:
        evolver_view = {k: v for k, v in res.items() if k != "per_instance"}
        Path(a.out).write_text(json.dumps(evolver_view))
    if not os.environ.get("EVOLVER_RESULT"):
        print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
