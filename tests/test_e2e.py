"""End-to-end tests with FakeLLMClient against toy Problems (spec §13)."""

import asyncio
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from evolver.cli import main as cli_main
from evolver.config import load_config
from evolver.controller import Controller
from evolver.llm import FakeLLMClient, LLMError
from evolver.report import status_text, write_report

from conftest import rewrite

ROOT = Path(__file__).resolve().parent.parent


def run_ctl(problem, responses, default="", tmp=None, overrides=None, tweak=None, **fake):
    cfg = load_config(problem)
    client = FakeLLMClient(responses, default, cfg.models, **fake)
    ctl = Controller.create(cfg, problem.parent / "runs", client, overrides)
    ctl.pause_retry_s = 0.05
    ctl.backoff_base_s = 0.001
    if tweak:
        tweak(ctl)
    status = asyncio.run(ctl.run(install_signals=False))
    ctl.store.close()
    return ctl, status


def q(run_dir, sql, *a):
    conn = sqlite3.connect(run_dir / "run.sqlite")
    try:
        return conn.execute(sql, a).fetchall()
    finally:
        conn.close()


def events(run_dir):
    return [json.loads(l) for l in (run_dir / "events.jsonl").read_text().splitlines()]


def test_full_run(toy):
    p = toy(max_evals=6)
    resp = [rewrite(f'value = "{"x" * k}"') for k in range(2, 8)]
    ctl, status = run_ctl(p, resp)
    assert status == "completed"
    rd = ctl.run_dir
    rows = dict(q(rd, "SELECT status, COUNT(*) FROM program GROUP BY status"))
    assert rows == {"evaluated": 7}                    # Seed + 6 Children
    best = ctl.db.best
    assert best.scores["xcount"].value == 7 and best.speedup == 7.0
    assert (rd / "best" / "source.py").read_text() == best.source
    assert json.loads((rd / "seed_scores.json").read_text())["xcount"]["value"] == 1
    types = {e["type"] for e in events(rd)}
    assert {"run_started", "new_best", "program_evaluated", "stage_finished", "budget_reached", "run_stopped"} <= types
    pd = rd / "programs" / best.id
    assert (pd / "proposal.txt").exists() and (pd / "prompt.txt").exists()
    assert (pd / "stages" / "count.1.json").exists() and (pd / "stages" / "count.1.stdout").exists()
    assert not (pd / "work").exists()                   # workdirs are deleted
    prompt = (pd / "prompt.txt").read_text()
    assert "EVOLVE-BLOCK-START main" in prompt and "<<<<<<< BLOCK" in prompt
    # LLM cost accounting: 6 calls x (1000 in * $1 + 200 out * $5) / 1e6
    assert q(rd, "SELECT SUM(cost_usd) FROM llm_call")[0][0] == pytest.approx(6 * 0.002)
    lock = (rd / "config.lock.toml").read_text()
    assert "random_seed = 7" in lock and "template_hash" in lock
    report = write_report(rd)
    html = report.read_text()
    assert "<svg" in html and "Lineage" in html and "Island 0" in html and "+value" in html
    assert "status: completed" in status_text(rd)


def test_invalid_and_duplicate(toy):
    p = toy(max_evals=1)
    resp = ["no edits at all", rewrite("x", name="nope"),
            rewrite('value = "x"'),                      # same as the Seed -> duplicate
            rewrite('value  =  "x"   '),                  # whitespace-only change -> duplicate
            rewrite('value = "xx"')]
    ctl, status = run_ctl(p, resp)
    rows = q(ctl.run_dir, "SELECT status, failure_reason FROM program ORDER BY iteration")
    st = [r[0] for r in rows]
    assert st == ["evaluated", "invalid", "invalid", "duplicate", "duplicate", "evaluated"]
    assert "no SEARCH/REPLACE" in rows[1][1] and "unknown block" in rows[2][1]
    # invalid Children are shown as failed siblings in later prompts
    prompts = [r.user for r in ctl.client.requests]
    assert any("FAILED" in u for u in prompts[1:])


def test_stage_failure_crash_and_timeout(toy):
    p = toy(timeout=1, max_evals=4)
    resp = [rewrite('value = "x"  # FAIL'), rewrite('value = "x"  # CRASH'),
            rewrite('value = "x"  # SLEEP'), rewrite('value = "xxx"')]
    t0 = time.monotonic()
    ctl, status = run_ctl(p, resp)
    assert time.monotonic() - t0 < 20
    rows = q(ctl.run_dir, "SELECT p.status, s.feedback FROM program p JOIN stage_result s ON s.program_id=p.id "
                          "ORDER BY p.iteration")
    assert rows[1] == ("failed", "1 x")
    assert rows[2][0] == "failed" and "boom" in rows[2][1]
    assert rows[3] == ("failed", "timed out after 1 s")
    assert rows[4][0] == "evaluated"


def test_pass_if(toy):
    p = toy(max_evals=2, stage_extra='pass_if = ["xcount < 3"]')
    ctl, _ = run_ctl(p, [rewrite('value = "xxxxx"'), rewrite('value = "xx"')])
    rows = q(ctl.run_dir, "SELECT p.status, s.feedback FROM program p JOIN stage_result s ON s.program_id=p.id "
                          "ORDER BY p.iteration")
    assert rows[1][0] == "failed" and "pass_if 'xcount < 3' failed" in rows[1][1]
    assert rows[2][0] == "evaluated"


def test_migration_multiple_islands(toy):
    p = toy(islands=3, migration_interval=1, max_evals=6)
    resp = [rewrite(f'value = "{"x" * k}"') for k in range(2, 8)]
    ctl, _ = run_ctl(p, resp)
    migr = q(ctl.run_dir, "SELECT from_island, to_island FROM migration")
    assert migr and all(dst == (src + 1) % 3 for src, dst in migr)
    islands = {r[0] for r in q(ctl.run_dir, "SELECT island_id FROM program WHERE parent_id IS NOT NULL")}
    assert islands == {0, 1, 2}                          # round-robin
    vias = {r[0] for r in q(ctl.run_dir, "SELECT joined_via FROM island_member")}
    assert {"seed", "child", "migration"} <= vias


def test_island_resets(toy):
    p = toy(islands=2, reset_interval=2, max_evals=4)
    resp = [rewrite(f'value = "{"x" * k}"') for k in range(2, 6)]
    ctl, _ = run_ctl(p, resp)
    assert any(e["type"] == "island_reset" for e in events(ctl.run_dir))


def test_reevaluation(toy):
    p = toy(max_evals=2, reeval="true", stage_extra="reevaluate = true")
    resp = [rewrite('value = "xxxx"  # NOISY'), rewrite('value = "xxxxxx"  # FLAKY')]
    ctl, _ = run_ctl(p, resp)
    rd = ctl.run_dir
    attempts = q(rd, "SELECT p.rationale, s.attempt, s.passed FROM stage_result s JOIN program p "
                     "ON p.id=s.program_id WHERE s.attempt=2")
    assert len(attempts) == 2
    progs = {r[0]: r for r in q(rd, "SELECT iteration, status, fitness, fitness_stderr FROM program")}
    # NOISY: attempts 4.0 and 3.5 with stderr 0.1 each -> inverse-variance mean 3.75
    assert progs[1][1] == "evaluated" and progs[1][2] == pytest.approx(3.75)
    assert progs[1][3] == pytest.approx(0.1 / 2 ** 0.5)
    # FLAKY fails its re-evaluation: marked failed and removed from the grids
    assert progs[2][1] == "failed"
    assert ctl.db.best.iteration == 1
    assert all(ctl.db.programs["p00002"].id not in i.grid.values() for i in ctl.db.islands)
    assert any(e["type"] == "reevaluated" for e in events(rd))


def test_pause_on_llm_errors_then_recover(toy):
    p = toy(max_evals=2)
    errs = [LLMError("server overloaded", "other")] * 10
    ctl, status = run_ctl(p, errs + [rewrite('value = "xx"'), rewrite('value = "xxx"')])
    ev = [e["type"] for e in events(ctl.run_dir)]
    assert "run_paused" in ev and "run_unpaused" in ev
    assert ev.index("run_paused") < ev.index("run_unpaused")
    assert status == "completed" and ctl.db.best.scores["xcount"].value == 3
    assert q(ctl.run_dir, "SELECT COUNT(*) FROM llm_call WHERE error IS NOT NULL")[0][0] == 10


def test_auth_error_stops_run(toy):
    p = toy(max_evals=5)
    ctl, status = run_ctl(p, [LLMError("invalid x-api-key", "auth")])
    assert status == "failed" and "authentication" in ctl.stop_reason


def test_cost_budget(toy):
    p = toy(max_evals=100, max_cost=0.005)              # each fake call costs $0.002
    ctl, status = run_ctl(p, [], default=lambda r: rewrite(f'value = "{"x" * (len(r.user) % 50 + 2)}"  # {time.time_ns()}'))
    assert status == "completed" and "max_cost_usd" in ctl.stop_reason
    assert q(ctl.run_dir, "SELECT COUNT(*) FROM llm_call")[0][0] == 3


def test_concurrency_and_backpressure(toy):
    p = toy(max_evals=12, conc=4)
    counter = iter(range(2, 100))
    ctl, status = run_ctl(p, [], default=lambda r: rewrite(f'value = "{"x" * next(counter)}"  # SLOW'),
                          delay_s=0.01, tweak=lambda c: setattr(c, "max_pending", 2))
    assert status == "completed"
    assert q(ctl.run_dir, "SELECT COUNT(*) FROM program WHERE status='evaluated'")[0][0] == 13
    # never more than max_pending Children queued/evaluating: proposals stop while 2 are pending
    assert q(ctl.run_dir, "SELECT COUNT(*) FROM llm_call")[0][0] == 12


def _cli(*args, cwd):
    return subprocess.Popen([sys.executable, "-m", "evolver", *args], cwd=cwd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, start_new_session=True,
                            env={**os.environ, "PYTHONPATH": str(ROOT)})


def _wait_for(pred, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


def test_kill_mid_stage_then_resume(toy, tmp_path):
    p = toy(max_evals=4, timeout=30)
    script = tmp_path / "fake.json"
    script.write_text(json.dumps([rewrite('value = "xx"  # SLOW'), rewrite('value = "xxx"  # SLOW'),
                                  rewrite('value = "xxxx"  # SLOW'), rewrite('value = "xxxxx"  # SLOW')]))
    runs = tmp_path / "runs"
    proc = _cli("run", str(p), "--runs-dir", str(runs), "--no-dashboard", "--fake-llm", str(script), cwd=tmp_path)

    def started_child():
        evs = list(runs.glob("*/events.jsonl"))
        return evs and any('"stage_started"' in l and '"p00002"' in l for l in evs[0].read_text().splitlines())
    assert _wait_for(started_child), proc.communicate()[0] if proc.poll() is not None else "timeout"
    os.killpg(proc.pid, signal.SIGKILL)                 # crash while p00002's Stage is running
    proc.wait()
    rd = next(runs.iterdir())
    before = dict(q(rd, "SELECT id, status FROM program"))
    assert before["p00002"] == "evaluating"
    # resume with the remaining scripted responses
    script.write_text(json.dumps([rewrite('value = "xxxx"  # SLOW'), rewrite('value = "xxxxx"  # SLOW')]))
    out = subprocess.run([sys.executable, "-m", "evolver", "resume", str(rd), "--no-dashboard",
                          "--fake-llm", str(script)], cwd=tmp_path, capture_output=True, text=True,
                         env={**os.environ, "PYTHONPATH": str(ROOT)}, timeout=120)
    if out.returncode != 0:
        Path(os.environ.get("EVOLVER_DEBUG_DIR", tmp_path)).joinpath("resume-fail.txt").write_text(out.stdout + out.stderr + "\n" + (rd / "events.jsonl").read_text())
    assert out.returncode == 0, out.stdout + out.stderr
    after = dict(q(rd, "SELECT id, status FROM program"))
    assert after["p00002"] == "evaluated"
    assert q(rd, "SELECT status FROM run")[0][0] == "completed"
    # the Seed's Stages were not re-run
    assert q(rd, "SELECT COUNT(*) FROM stage_result WHERE program_id='p00000'")[0][0] == 1
    assert "run_resumed" in [e["type"] for e in events(rd)]
    n_eval = q(rd, "SELECT COUNT(*) FROM program WHERE status IN ('evaluated','failed') AND parent_id IS NOT NULL")[0][0]
    assert n_eval == 4                                   # max_evaluations respected across the resume
    assert (rd / "report.html").exists()


def test_ctrl_c_stops_gracefully(toy, tmp_path):
    p = toy(max_evals=50, timeout=30)
    script = tmp_path / "fake.json"
    script.write_text(json.dumps({"responses": [], "default": rewrite('value = "xx"  # SLOW')}))
    runs = tmp_path / "runs"
    proc = _cli("run", str(p), "--runs-dir", str(runs), "--no-dashboard", "--fake-llm", str(script), cwd=tmp_path)
    assert _wait_for(lambda: any('"stage_started"' in l and "p00001" in l
                                 for f in runs.glob("*/events.jsonl") for l in f.read_text().splitlines()))
    os.kill(proc.pid, signal.SIGINT)
    out, _ = proc.communicate(timeout=60)
    rd = next(runs.iterdir())
    assert q(rd, "SELECT status FROM run")[0][0] == "stopped", out
    assert "interrupted" in out


def test_check_and_init_cli(tmp_path, capsys):
    d = tmp_path / "newprob"
    assert cli_main(["init", str(d)]) == 0
    assert cli_main(["check", str(d)]) == 0
    out = capsys.readouterr().out
    assert "Seed passed every Stage" in out and "time_ms" in out and "Projected cost" in out
