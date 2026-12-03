"""Toy Problems for end-to-end tests (spec §13, §15 `toy-*`): Fitness = number of `x` in the block."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

STAGE = r'''
import json, os, sys, time
src = open(os.environ["EVOLVER_PROGRAM"]).read()
body = src.split("EVOLVE-BLOCK-START")[1].split("\n", 1)[1].split("EVOLVE-BLOCK-END")[0]
if "SLEEP" in body:
    time.sleep(30)
if "SLOW" in body:
    time.sleep(1.5)
if "CRASH" in body:
    print("boom: crashed on purpose", file=sys.stderr)
    sys.exit(3)
attempt = int(os.environ["EVOLVER_ATTEMPT"])
n = body.count("x")
scores = {"xcount": {"value": n, "stderr": 0.1}, "blen": len(body)}
if "NOISY" in body and attempt > 1:
    scores["xcount"] = {"value": n - 0.5, "stderr": 0.1}
if "FLAKY" in body and attempt > 1:
    json.dump({"passed": False, "feedback": "flaky on re-run"}, open(os.environ["EVOLVER_RESULT"], "w"))
    sys.exit(0)
assert os.environ["EVOLVER_STAGE"] and os.environ["EVOLVER_PROGRAM_ID"]
json.dump({"passed": "FAIL" not in body, "scores": scores, "feedback": f"{n} x"},
          open(os.environ["EVOLVER_RESULT"], "w"))
'''

SEED = '''\
# toy program
# EVOLVE-BLOCK-START main
value = "x"
# EVOLVE-BLOCK-END
print(value)
'''

BASE_TOML = '''
[problem]
name = "toy-x"
description = "Put as many x characters into the block as you can."
source = "src/prog.py"
seed = 7

[fitness]
score = "xcount"
direction = "maximize"
margin = 0.0
z = 0.0

[[features]]
name = "len"
source = "builtin:length"
intervals = 5

[[stages]]
name = "count"
command = "python3 stages/count.py"
timeout_s = {timeout}
{stage_extra}

[islands]
count = {islands}
migration_interval = {migration_interval}
migrants = 1
reset_interval = {reset_interval}

[[models]]
id = "fake-model"
weight = 1.0
input_usd_per_mtok = 1.0
output_usd_per_mtok = 5.0

[llm]
max_concurrent_calls = {conc}

[budget]
max_evaluations = {max_evals}
max_cost_usd = {max_cost}

[reevaluation]
enabled = {reeval}
top_k = 3
runs = 1
'''


def make_toy(root: Path, *, timeout=20, islands=1, migration_interval=50, reset_interval=0, conc=1,
             max_evals=10, max_cost=10.0, reeval="false", stage_extra="", extra="") -> Path:
    d = root / "toy"
    (d / "src").mkdir(parents=True)
    (d / "stages").mkdir()
    (d / "src" / "prog.py").write_text(SEED)
    (d / "stages" / "count.py").write_text(STAGE)
    (d / "problem.toml").write_text(BASE_TOML.format(
        timeout=timeout, islands=islands, migration_interval=migration_interval, reset_interval=reset_interval,
        conc=conc, max_evals=max_evals, max_cost=max_cost, reeval=reeval, stage_extra=stage_extra) + extra)
    return d


def rewrite(body: str, name: str = "main") -> str:
    return f"Idea: more x.\n<<<<<<< BLOCK {name}\n{body}\n>>>>>>> BLOCK\n"


@pytest.fixture
def toy(tmp_path):
    return lambda **kw: make_toy(tmp_path, **kw)
