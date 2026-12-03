"""Build the frozen dataset: instances, msolve reference bases and a manifest of checksums.

    python3 data/build_dataset.py            # writes data/instances/, data/refs/, data/manifest.json

Splits (see PLAN.md §5):
  train       evolution fitness (p = 2^31-1)
  validation  next size of every training family; used to select among evolved programs
  test_size   larger sizes of the training families (frozen; not run until the end)
  test_family held-out families: Henrion (msolve examples), Reimer
  test_prime  train + test_size instances regenerated with p = 65521 and p = 2^30+3

The reference for an instance is msolve's reduced Gröbner basis (grevlex), canonicalised by the
engine (`gbrun --canon`); only its SHA-256 and size are stored.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "data"))
from families import (critical_points, cyclic, eco, katsura, line_mq, minrank, noon,  # noqa: E402
                      planted_mq, points_mq, random_dense, reimer, to_ms)

P31, P16, P30 = 2147483647, 65521, 1073741827

# name -> (generator, args); random families get a fixed seed per instance name
def spec(p: int) -> dict[str, tuple]:
    return {
        **{f"katsura{n}": (katsura, (n,)) for n in range(5, 10)},
        **{f"cyclic{n}": (cyclic, (n,)) for n in range(5, 9)},
        **{f"eco{n}": (eco, (n,)) for n in range(7, 12)},
        **{f"noon{n}": (noon, (n,)) for n in range(4, 9)},
        **{f"reimer{n}": (reimer, (n,)) for n in (5, 6)},
        **{f"cp_d3_n{n}": (critical_points, (n, 3, p, 100 + n)) for n in range(4, 8)},
        **{f"cp_d4_n{n}": (critical_points, (n, 4, p, 200 + n)) for n in range(4, 7)},
        **{f"dense2_sq_n{n}": (random_dense, (n, n, 2, p, 300 + n)) for n in range(5, 9)},
        **{f"dense2_und_n{n}": (random_dense, (n, n - 1, 2, p, 400 + n)) for n in range(6, 10)},
        **{f"dense3_sq_n{n}": (random_dense, (n, n, 3, p, 500 + n)) for n in range(4, 7)},
        "minrank_m4_r2_k4": (minrank, (4, 2, 4, p, 600)),
        "minrank_m5_r3_k4": (minrank, (5, 3, 4, p, 601)),
        "minrank_m5_r2_k9": (minrank, (5, 2, 9, p, 602)),
        "minrank_m6_r4_k4": (minrank, (6, 4, 4, p, 603)),
        # stage 2: overdetermined families (MinRank via the modular generator, planted MQ)
        **{f"mq_n{n}_m{m}": (planted_mq, (n, m, p, 700 + 10 * n + m))
           for n in range(5, 11) for m in sorted({(6 * n + 4) // 5, (3 * n + 1) // 2, 2 * n})},
        "minrank_m5_r3_k5": (minrank, (5, 3, 5, p, 622)),
        "minrank_m6_r4_k4b": (minrank, (6, 4, 4, p, 614)),
        "minrank_m7_r5_k4": (minrank, (7, 5, 4, p, 616)),
        "minrank_m6_r3_k9": (minrank, (6, 3, 9, p, 615)),
        # stage 2b: overdetermined systems without a single planted root
        **{f"pts_n{n}_m{m}_k{K}": (points_mq, (n, m, K, p, 900 + 100 * n + 10 * m + K))
           for n in range(5, 10) for m in sorted({(6 * n + 4) // 5, (3 * n + 1) // 2, 2 * n})
           for K in sorted({2, (n + 1) // 2, n})},
        **{f"line_n{n}_m{m}": (line_mq, (n, m, p, 800 + 10 * n + m))
           for n in range(5, 10) for m in sorted({(6 * n + 4) // 5, (3 * n + 1) // 2, 2 * n})},
    }

SPLITS = {
    "train": ["katsura5", "katsura6", "katsura7", "cyclic5", "cyclic6", "eco7", "eco8", "eco9",
              "noon4", "noon5", "noon6", "cp_d3_n4", "cp_d3_n5", "cp_d4_n4", "dense2_sq_n5",
              "dense2_sq_n6", "dense2_und_n6", "dense2_und_n7", "dense3_sq_n4", "minrank_m4_r2_k4",
              "minrank_m5_r3_k4"],
    "validation": ["katsura8", "cyclic7", "eco10", "noon7", "cp_d3_n6", "cp_d4_n5", "dense2_sq_n7",
                   "dense2_und_n8", "dense3_sq_n5", "minrank_m5_r2_k9"],
    "test_size": ["katsura9", "cyclic8", "eco11", "noon8", "cp_d3_n7", "cp_d4_n6", "dense2_sq_n8",
                  "dense2_und_n9", "dense3_sq_n6", "minrank_m6_r4_k4"],
    "test_family": ["reimer5", "reimer6", "henrion5", "henrion6", "henrion7"],
    # stage 2 (overdetermined focus). One instance per shape: random coefficients of the same shape
    # give identical operation counts, so further seeds add nothing.
    "train_od": ["mq_n5_m6", "mq_n5_m8", "mq_n6_m8", "mq_n6_m9", "mq_n6_m12", "mq_n7_m9", "mq_n7_m11",
                 "mq_n7_m14", "minrank_m5_r3_k5", "minrank_m6_r4_k4b"],
    "validation_od": ["mq_n8_m10", "mq_n8_m12", "mq_n8_m16", "minrank_m7_r5_k4"],
    "test_od": ["mq_n9_m11", "mq_n9_m14", "mq_n9_m18", "mq_n10_m12", "mq_n10_m15", "mq_n10_m20",
                "minrank_m6_r3_k9"],
    # stage 2b: K random points (K >= 2) or a random line, so no single-root shortcut applies
    "train_od2": ["pts_n5_m6_k3", "pts_n5_m8_k5", "pts_n6_m8_k2", "pts_n6_m9_k6", "pts_n6_m12_k3",
                  "pts_n7_m9_k4", "pts_n7_m11_k7", "pts_n7_m14_k2", "line_n5_m6", "line_n6_m9",
                  "line_n7_m11", "line_n7_m14"],
    "validation_od2": ["pts_n8_m10_k4", "pts_n8_m12_k8", "pts_n8_m16_k2", "line_n8_m10", "line_n8_m16"],
    "test_od2": ["pts_n9_m11_k5", "pts_n9_m14_k9", "pts_n9_m18_k2", "line_n9_m11", "line_n9_m14",
                 "line_n9_m18"],
}
# Henrion systems: msolve-examples (gitlab.lip6.fr/eder/msolve-examples, zero-dimensional/henrionN.ms),
# converted from rational to GF(p) coefficients; stored as files in data/external/.
EXTERNAL = {"henrion5", "henrion6", "henrion7"}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def gbrun() -> Path:
    exe = Path(tempfile.gettempdir()) / "gbrun_canon"
    subprocess.run(["g++", "-O2", "-std=c++17", "-DGB_MAXV=128", f"-I{ROOT/'engine'}", str(ROOT / "engine/main.cpp"),
                    str(ROOT / "engine/algos/buchberger.cpp"), "-o", str(exe)], check=True)
    return exe


def reference(ms: Path, exe: Path, timeout: int = 3600) -> dict:
    with tempfile.TemporaryDirectory() as td:
        out, canon = Path(td) / "out", Path(td) / "canon"
        subprocess.run(["msolve", "-g", "2", "-f", str(ms), "-o", str(out)], check=True, timeout=timeout,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run([str(exe), "--canon", str(ms), str(out), str(canon)], check=True)
        return {"ref_sha256": sha(canon), "ref_size": sum(1 for _ in canon.open())}


def main() -> None:
    exe = gbrun()
    manifest = {"primes": {"default": P31, "test_prime": [P16, P30]}, "splits": {}}
    jobs = [(s, n, P31) for s, names in SPLITS.items() for n in names]
    jobs += [("test_prime", n, p) for p in (P16, P30) for n in SPLITS["train"] + SPLITS["test_size"]]
    jobs += [("test_prime", n, P16) for n in SPLITS["test_od"] + SPLITS["test_od2"]]
    old = json.loads((ROOT / "data/manifest.json").read_text()) if (ROOT / "data/manifest.json").exists() else {"splits": {}}
    for split, name, p in jobs:
        d = ROOT / "data/instances" / split
        d.mkdir(parents=True, exist_ok=True)
        fname = name if split != "test_prime" else f"{name}_p{p}"
        ms = d / f"{fname}.ms"
        if name in EXTERNAL:
            src = (ROOT / "data/external" / f"{name}.ms").read_text().split("\n", 2)
            ms.write_text(src[0] + "\n" + str(p) + "\n" + src[2])
        elif not ms.exists():
            gen, args = spec(p)[name]
            ms.write_text(to_ms(*gen(*args), p))
        prev = old["splits"].get(split, {}).get(fname)
        if prev and prev["sha256"] == sha(ms):
            entry = prev                                  # unchanged instance: keep its reference
        else:
            entry = {"file": str(ms.relative_to(ROOT)), "sha256": sha(ms), "prime": p, **reference(ms, exe)}
        manifest["splits"].setdefault(split, {})[fname] = entry
        print(split, fname, entry["ref_size"], flush=True)
    (ROOT / "data/manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
