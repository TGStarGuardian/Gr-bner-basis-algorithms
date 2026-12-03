import asyncio
import math
import random
import statistics
import tomllib

import pytest

from evolver import tomlw
from evolver.blocks import BlockError, blocks_hash, complexity, length, parse_blocks
from evolver.budget import BudgetTracker
from evolver.config import ConfigError, load_config
from evolver.database import ProgramDatabase
from evolver.features import FeatureSpace
from evolver.config import FeatureSpec
from evolver.fitness import FitnessModel
from evolver.program import Program
from evolver.proposal import ProposalError, apply_proposal
from evolver.resources import ResourcePool
from evolver.sampler import Sampler
from evolver.scores import Score, StageResult, merge_scores, parse_result_json, parse_score
from evolver.llm import FakeLLMClient, LLMError, LLMRequest, complete_with_retry

SRC = """#include <x.h>
// EVOLVE-BLOCK-START kernel
int f(int a) {
    return a + 1;
}
// EVOLVE-BLOCK-END
int main() { return f(1); }
# EVOLVE-BLOCK-START
x = 1
# EVOLVE-BLOCK-END
"""


# ---------------------------------------------------------------- Evolve blocks
def test_parse_blocks_names_and_bodies():
    bs = parse_blocks(SRC)
    assert [b.name for b in bs] == ["kernel", "block1"]
    assert bs[0].body == "int f(int a) {\n    return a + 1;\n}\n"
    assert bs[1].body == "x = 1\n"


@pytest.mark.parametrize("src,msg", [
    ("no blocks here\n", "no Evolve block"),
    ("EVOLVE-BLOCK-START a\nEVOLVE-BLOCK-START b\nEVOLVE-BLOCK-END\nEVOLVE-BLOCK-END\n", "nest"),
    ("EVOLVE-BLOCK-START a\nx\n", "not closed"),
    ("EVOLVE-BLOCK-END\n", "without a start"),
    ("EVOLVE-BLOCK-START a\nEVOLVE-BLOCK-END\nEVOLVE-BLOCK-START a\nEVOLVE-BLOCK-END\n", "duplicate"),
])
def test_parse_blocks_errors(src, msg):
    with pytest.raises(BlockError, match=msg):
        parse_blocks(src)


def test_blocks_hash_normalizes_whitespace():
    a = "// EVOLVE-BLOCK-START k\nint  x =\t1;   \n\n\nint y;\n// EVOLVE-BLOCK-END\nother"
    b = "// EVOLVE-BLOCK-START k\nint x = 1;\nint y;\n// EVOLVE-BLOCK-END\nother changed"
    c = "// EVOLVE-BLOCK-START k\nint x = 2;\nint y;\n// EVOLVE-BLOCK-END\n"
    assert blocks_hash(a) == blocks_hash(b) != blocks_hash(c)


def test_complexity_and_length():
    src = "# EVOLVE-BLOCK-START\nx = a + b * 2\n# EVOLVE-BLOCK-END\n"
    assert complexity(src, is_python=True) > 0
    csrc = "// EVOLVE-BLOCK-START\nx = a + b * 2; // comment\n// EVOLVE-BLOCK-END\n"
    assert complexity(csrc, is_python=False) == 8    # x = a + b * 2 ;
    assert length(csrc) == len("x=a+b*2;//comment")


# ---------------------------------------------------------------- Proposals
def test_apply_edits_in_order():
    resp = ("Make it faster.\n<<<<<<< SEARCH\n    return a + 1;\n=======\n    return a + 2;\n>>>>>>> REPLACE\n"
            "<<<<<<< SEARCH\n    return a + 2;\n=======\n    return a + 3;\n>>>>>>> REPLACE\n")
    out = apply_proposal(SRC, resp)
    assert "return a + 3;" in out.source and out.format == "edits"
    assert out.rationale == "Make it faster."
    assert out.source.replace("a + 3", "a + 1") == SRC


def test_apply_rewrite_strips_fences():
    resp = "New version.\n<<<<<<< BLOCK block1\n```python\nx = 42\n```\n>>>>>>> BLOCK"
    out = apply_proposal(SRC, resp)
    assert parse_blocks(out.source)[1].body == "x = 42\n"
    assert out.format == "rewrite"


def test_rewrite_with_echoed_markers_is_accepted():
    resp = ("<<<<<<< BLOCK kernel\n// EVOLVE-BLOCK-START kernel\nint f(int a) { return a; }\n"
            "// EVOLVE-BLOCK-END\n>>>>>>> BLOCK")
    out = apply_proposal(SRC, resp)
    assert parse_blocks(out.source)[0].body == "int f(int a) { return a; }\n"
    assert out.source.count("EVOLVE-BLOCK-START") == 2
    # whole-file echo with the unchanged fixed prefix is accepted...
    full = ("<<<<<<< BLOCK kernel\n#include <x.h>\n\n// EVOLVE-BLOCK-START kernel\nint g;\n"
            "// EVOLVE-BLOCK-END\nint main() { return f(1); }\n>>>>>>> BLOCK")
    assert parse_blocks(apply_proposal(SRC, full).source)[0].body == "int g;\n"
    # ...but changing the fixed code is not
    with pytest.raises(ProposalError, match="outside the Evolve block"):
        apply_proposal(SRC, full.replace("#include <x.h>", "#include <y.h>"))
    # a different (renamed) marker is still a violation
    with pytest.raises(ProposalError, match="marker"):
        apply_proposal(SRC, "<<<<<<< BLOCK kernel\n// EVOLVE-BLOCK-START other\nx\n// EVOLVE-BLOCK-END\n>>>>>>> BLOCK")


@pytest.mark.parametrize("resp,msg", [
    ("just prose", "no SEARCH/REPLACE"),
    ("<<<<<<< SEARCH\nnot there\n=======\ny\n>>>>>>> REPLACE", "not found"),
    ("<<<<<<< SEARCH\n# EVOLVE-BLOCK-END\n=======\ny\n>>>>>>> REPLACE", "marker"),
    ("<<<<<<< SEARCH\nint main() { return f(1); }\n=======\nint main() { return 0; }\n>>>>>>> REPLACE",
     "not entirely inside"),
    ("<<<<<<< SEARCH\n}\n// EVOLVE\n=======\n}\n>>>>>>> REPLACE", "not entirely inside"),
    ("<<<<<<< BLOCK nope\nx\n>>>>>>> BLOCK", "unknown block"),
])
def test_apply_invalid(resp, msg):
    with pytest.raises(ProposalError, match=msg):
        apply_proposal(SRC, resp)


def test_apply_search_found_twice():
    src = "# EVOLVE-BLOCK-START\na = 1\na = 1\n# EVOLVE-BLOCK-END\n"
    with pytest.raises(ProposalError, match="2 times"):
        apply_proposal(src, "<<<<<<< SEARCH\na = 1\n=======\nb\n>>>>>>> REPLACE")


def test_edit_crossing_block_boundary():
    src = "# EVOLVE-BLOCK-START a\nx\n# EVOLVE-BLOCK-END\nfixed\n# EVOLVE-BLOCK-START b\ny\n# EVOLVE-BLOCK-END\n"
    with pytest.raises(ProposalError):
        apply_proposal(src, "<<<<<<< SEARCH\nx\n# EVOLVE-BLOCK-END\nfixed\n=======\nz\n>>>>>>> REPLACE")


# ---------------------------------------------------------------- Scores
def test_parse_score_forms():
    assert parse_score("a", 3).value == 3.0
    s = parse_score("a", {"value": 2.0, "stderr": 0.5, "n": 4})
    assert (s.value, s.stderr, s.n) == (2.0, 0.5, 4)
    s = parse_score("a", {"samples": [1, 2, 3, 4, 100]})
    assert s.value == 3 and s.n == 5
    assert s.stderr == pytest.approx(1.2533 * statistics.stdev([1, 2, 3, 4, 100]) / math.sqrt(5))


def test_parse_result_json_validation():
    with pytest.raises(ValueError):
        parse_result_json({"scores": {}})
    with pytest.raises(ValueError):
        parse_result_json({"passed": True, "scores": {"a": "fast"}})
    passed, scores, fb = parse_result_json({"passed": True, "feedback": "z" * 5000})
    assert passed and len(fb) == 2000


def test_merge_scores():
    m = merge_scores([Score(10, 1.0), Score(12, 2.0)])
    w1, w2 = 1, 0.25
    assert m.value == pytest.approx((10 * w1 + 12 * w2) / (w1 + w2))
    assert m.stderr == pytest.approx(math.sqrt(1 / (w1 + w2)))
    m = merge_scores([Score(10), Score(14)])
    assert m.value == 12 and m.stderr == pytest.approx(statistics.stdev([10, 14]) / math.sqrt(2))


# ---------------------------------------------------------------- config
def _write(tmp_path, toml, src="# EVOLVE-BLOCK-START\nx\n# EVOLVE-BLOCK-END\n"):
    (tmp_path / "p.py").write_text(src)
    (tmp_path / "problem.toml").write_text(toml)
    return tmp_path


MIN = """
[problem]
name = "t"
description = "d"
source = "p.py"
[fitness]
score = "s"
direction = "minimize"
[[features]]
name = "c"
source = "builtin:complexity"
[[stages]]
name = "a"
command = "true"
[[models]]
id = "m"
input_usd_per_mtok = 1
output_usd_per_mtok = 1
"""


def test_config_defaults(tmp_path):
    cfg = load_config(_write(tmp_path, MIN))
    assert cfg.raw["islands"]["count"] == 4 and cfg.raw["fitness"]["margin"] == 0.0
    assert cfg.stages[0].timeout_s == 600 and cfg.raw["reevaluation"]["enabled"] is False
    assert cfg.max_pending_children() == 2 * cfg.resources["local"]
    assert any("fewer Islands" in w for w in cfg.warnings) is False   # 500/4 = 125


@pytest.mark.parametrize("extra,msg", [
    ("[bogus]\nx=1\n", "unknown top-level"),
    ("[llm]\nfoo = 1\n", "unknown key llm.foo"),
    ("[[stages]]\nname = \"a\"\ncommand = \"x\"\n", "duplicate stage"),
    ("[[stages]]\nname = \"b\"\ncommand = \"x\"\npass_if = [\"s ~ 3\"]\n", "bad pass_if"),
    ("[[stages]]\nname = \"b\"\ncommand = \"x\"\nresources = { gpu = 1 }\n", "unknown resource"),
    ("[islands]\ncount = \"four\"\n", "expected int"),
])
def test_config_errors(tmp_path, extra, msg):
    with pytest.raises(ConfigError, match=msg):
        load_config(_write(tmp_path, MIN + extra))


def test_config_no_blocks(tmp_path):
    with pytest.raises(ConfigError, match="no Evolve block"):
        load_config(_write(tmp_path, MIN, src="plain\n"))


def test_toml_writer_roundtrip(tmp_path):
    cfg = load_config(_write(tmp_path, MIN))
    data = {**cfg.raw, "lock": {"x": "a\"b", "h": {"f.sh": "abc"}}}
    back = tomllib.loads(tomlw.dumps(data))
    assert back["lock"]["h"] == {"f.sh": "abc"}
    assert back["stages"][0]["name"] == "a" and back["sampling"] == cfg.raw["sampling"]


# ---------------------------------------------------------------- fitness / comparison
class _Cfg:
    def __init__(self, margin=0.0, z=2.0, direction="minimize"):
        self.raw = {"fitness": {"margin": margin, "z": z, "score": "t", "direction": direction, "function": None}}


def test_comparison_rule():
    fm = FitnessModel(_Cfg(margin=0.02, z=2.0))
    assert fm.better(-90, None, -100, None)            # 10 % better
    assert not fm.better(-99, None, -100, None)        # only 1 %
    assert not fm.better(-90, 4.0, -100, 4.0)          # 10 < 2*sqrt(32)=11.3
    assert fm.better(-90, 1.0, -100, 1.0)
    f, se = fm.fitness({"t": Score(12.1, 0.2)})
    assert (f, se) == (-12.1, 0.2)
    assert fm.speedup({"t": Score(10)}, -10, {"t": Score(40)}, -40) == 4.0


# ---------------------------------------------------------------- features
def test_adaptive_intervals():
    fs = FeatureSpace([FeatureSpec("a", "builtin:length", intervals=4)])
    for v in [0, 10, 20, 30, 40]:
        fs.add((v,))
    assert fs.cuts[0] == [10, 20, 30]                       # even split of [0, 40]
    assert fs.niche_of((0,)) == (0,) and fs.niche_of((40,)) == (3,) and fs.niche_of((25,)) == (2,)
    for v in range(15):
        fs.add((100 + v,))                                  # now 20 values: quantiles
    vals = sorted(v[0] for v in fs.values)
    assert len(fs.values) == 20
    assert fs.cuts[0][1] == pytest.approx(statistics.median(vals))
    before = list(fs.cuts[0])
    for v in range(10):
        fs.add((1000,))                                     # not recomputed until 70
    assert fs.cuts[0] == before


def test_fixed_boundaries():
    fs = FeatureSpace([FeatureSpec("a", "builtin:length", intervals=5, boundaries=[10, 50, 100, 500])])
    fs.add((3,))
    assert [fs.niche_of((v,))[0] for v in (5, 10, 60, 499, 1e9)] == [0, 1, 2, 3, 4]


# ---------------------------------------------------------------- resources
def test_resource_pool_fifo_and_capacity():
    async def main():
        pool = ResourcePool({"gpu": 1, "local": 4})
        order = []

        async def job(name, needs, dur):
            async with pool.hold(needs):
                order.append(("start", name))
                assert pool.used["gpu"] <= 1
                await asyncio.sleep(dur)
                order.append(("end", name))
        await asyncio.gather(job("a", {"gpu": 1}, 0.05), job("b", {"gpu": 1}, 0.01),
                             job("c", {"local": 1}, 0.01))
        return order
    order = asyncio.run(main())
    assert order.index(("end", "a")) < order.index(("start", "b"))
    assert order.index(("start", "c")) < order.index(("end", "a"))     # different resource not blocked


def test_resource_pool_cancel_waiter():
    async def main():
        pool = ResourcePool({"r": 1})
        await pool.acquire({"r": 1})
        t = asyncio.create_task(pool.acquire({"r": 1}))
        await asyncio.sleep(0)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
        pool.release({"r": 1})
        assert pool.used["r"] == 0 and pool.waiting() == 0
    asyncio.run(main())


# ---------------------------------------------------------------- budget / llm retry
def test_budget():
    b = BudgetTracker({"max_evaluations": 3, "max_cost_usd": 1.0, "max_wall_clock_h": 0,
                       "target_fitness": None, "plateau_evaluations": 2})
    assert b.exhausted() is None
    b.record_call(1.5)
    assert "max_cost" in b.exhausted()
    b.cost = 0
    assert "max_evaluations" in b.exhausted(committed=3)
    assert "plateau" in b.exhausted(evals_since_best=2)


def test_retry_backoff():
    sleeps = []

    async def fake_sleep(s):
        sleeps.append(s)
    client = FakeLLMClient([LLMError("429", "retryable")] * 4 + ["ok"])
    r = asyncio.run(complete_with_retry(client, LLMRequest("m", "", "", 10, 1), sleep=fake_sleep))
    assert r.text == "ok" and sleeps == [1, 2, 4, 8]
    client = FakeLLMClient([LLMError("bad key", "auth"), "ok"])
    with pytest.raises(LLMError):
        asyncio.run(complete_with_retry(client, LLMRequest("m", "", "", 10, 1), sleep=fake_sleep))


# ---------------------------------------------------------------- database / sampler / migration
def _db(tmp_path, islands=2, **samp):
    toml = MIN.replace('direction = "minimize"', 'direction = "maximize"') + f"""
[islands]
count = {islands}
migration_interval = 2
migrants = 1
reset_interval = 0
"""
    if samp:
        toml += "[sampling]\n" + "".join(f"{k} = {v}\n" for k, v in samp.items())
    cfg = load_config(_write(tmp_path, toml))
    rng = random.Random(1)
    return ProgramDatabase(cfg, None, FitnessModel(cfg), rng), rng


def _prog(db, value, island=0, body=None, parent=None):
    pid, it = db.new_id()
    body = body or ("x" * int(value) + f"  # {pid}")
    src = f"# EVOLVE-BLOCK-START\n{body}\n# EVOLVE-BLOCK-END\n"
    p = Program(pid, parent, island, "evaluating", src, blocks_hash=blocks_hash(src), iteration=it)
    p.stage_results.append(StageResult("a", 1, True, {"s": Score(float(value))}))
    db.insert(p)
    return p


def test_seed_on_every_island_and_migration(tmp_path):
    db, _ = _db(tmp_path)
    seed = _prog(db, 1, island=None)
    db.finish_seed(seed)
    assert all(seed.id in i.members and seed.id in i.grid.values() for i in db.islands)
    a = _prog(db, 5, 0, parent=seed.id)
    db.finish(a)
    assert db.best_id == a.id and a.speedup == 5.0
    b = _prog(db, 3, 0, parent=seed.id)
    db.finish(b)       # Island 0 completed 2 evaluations: its best Elite migrates to Island 1
    assert a.id in db.islands[1].members


def test_niche_tie_prefers_shorter(tmp_path):
    db, _ = _db(tmp_path, islands=1)
    seed = _prog(db, 1, None, body="x")
    db.finish_seed(seed)
    long_ = _prog(db, 2, 0, body="xx  " + "#" * 3)
    db.finish(long_)
    short = _prog(db, 2, 0, body="xx")
    db.finish(short)
    assert db.wins(short, long_) and not db.wins(long_, short)
    assert db.islands[0].grid[db.niche_of(short)] == short.id


def test_reset_islands(tmp_path):
    db, _ = _db(tmp_path, islands=4)
    seed = _prog(db, 1, None)
    db.finish_seed(seed)
    progs = []
    for i, v in enumerate([10, 2, 30, 4]):
        p = _prog(db, v, i)
        db.finish(p)
        progs.append(p)
    losers = db.reset_islands()
    assert sorted(losers) == [1, 3]
    for l in losers:
        assert len(db.islands[l].members) == 1
        assert db.islands[l].members[0] in (progs[0].id, progs[2].id)


def test_sampling_distribution(tmp_path):
    db, rng = _db(tmp_path, islands=1, exploit=1.0, explore=0.0, global_top=0.0, temperature=1.0)
    seed = _prog(db, 1, None, body="x")
    db.finish_seed(seed)
    ps = [_prog(db, v, 0, body=" + ".join(["x"] * (v * 4))) for v in (2, 3, 4, 5)]
    for p in ps:
        db.finish(p)
    s = Sampler(db, rng)
    elites = db.elites(db.islands[0])
    m = len(elites)
    assert m >= 3
    counts = {e.id: 0 for e in elites}
    N = 6000
    for _ in range(N):
        counts[s.sample(0).parent.id] += 1
    weights = [math.exp(1 - i / (m - 1)) for i in range(m)]
    for e, w in zip(elites, weights):
        assert counts[e.id] / N == pytest.approx(w / sum(weights), abs=0.025)
    ctx = s.sample(0)
    assert ctx.parent.id not in [p.id for p in ctx.inspirations]
    assert len({p.id for p in ctx.inspirations}) == len(ctx.inspirations)
