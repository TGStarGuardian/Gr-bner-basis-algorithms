"""Tests for the two extensions added for the Gröbner project: SubagentClient and extra Seeds."""

import asyncio
import json
import threading
import time
from pathlib import Path

import pytest

from evolver.config import ConfigError, load_config
from evolver.controller import Controller
from evolver.llm import LLMError, LLMRequest, SubagentClient

from conftest import rewrite


def _answer_queue(qdir: Path, answer, stop: threading.Event, seen: list):
    """A stand-in for the orchestrating agent: answers every pending request."""
    pending, done = qdir / "pending", qdir / "done"
    while not stop.is_set():
        for f in sorted(pending.glob("*.json")):
            body = json.loads(f.read_text())
            if body["id"] in seen:
                continue
            seen.append(body["id"])
            tmp = done / f".{body['id']}.tmp"
            tmp.write_text(answer(body, len(seen)))
            tmp.rename(done / f"{body['id']}.txt")
        time.sleep(0.01)


def test_subagent_client_roundtrip(tmp_path):
    c = SubagentClient(tmp_path / "q", poll_s=0.01)
    stop, seen = threading.Event(), []
    t = threading.Thread(target=_answer_queue, args=(tmp_path / "q", lambda b, n: "ANSWER " + b["user"], stop, seen))
    t.start()
    try:
        r = asyncio.run(c.complete(LLMRequest("subagent", "sys", "hello", 100, 1.0)))
    finally:
        stop.set(); t.join()
    assert r.text == "ANSWER hello" and r.cost_usd == 0.0
    assert not list((tmp_path / "q" / "pending").glob("*.json"))   # request removed once answered


def test_subagent_client_error_and_timeout(tmp_path):
    c = SubagentClient(tmp_path / "q", poll_s=0.01, timeout_s=0.2)
    with pytest.raises(LLMError, match="no answer"):
        asyncio.run(c.complete(LLMRequest("subagent", "", "x", 10, 1.0)))

    async def go():
        task = asyncio.create_task(c.complete(LLMRequest("subagent", "", "y", 10, 1.0)))
        await asyncio.sleep(0.05)
        rid = json.loads(next((tmp_path / "q" / "pending").glob("*.json")).read_text())["id"]
        (tmp_path / "q" / "done" / f"{rid}.error").write_text("cannot do it")
        return await task
    with pytest.raises(LLMError, match="cannot do it"):
        asyncio.run(go())


def _with_extra_seed(problem: Path, body='value = "xxx"') -> Path:
    alt = (problem / "src" / "prog.py").read_text().replace('value = "x"', body)
    (problem / "src" / "alt.py").write_text(alt)
    t = problem / "problem.toml"
    t.write_text(t.read_text().replace("seed = 7", 'seed = 7\nextra_seeds = ["src/alt.py"]', 1))
    return problem


def test_extra_seed_missing_is_config_error(toy):
    p = toy()
    t = p / "problem.toml"
    t.write_text(t.read_text().replace("seed = 7", 'seed = 7\nextra_seeds = ["src/nope.py"]', 1))
    with pytest.raises(ConfigError, match="extra_seeds"):
        load_config(p)


def test_extra_seed_lands_on_its_own_island_via_subagent_queue(toy, tmp_path):
    p = _with_extra_seed(toy(islands=2, max_evals=4))
    cfg = load_config(p)
    qdir = tmp_path / "queue"
    client = SubagentClient(qdir, poll_s=0.01)
    ctl = Controller.create(cfg, p.parent / "runs", client, None)
    ctl.pause_retry_s = 0.05
    stop, seen = threading.Event(), []
    ans = lambda b, n: rewrite('value = "' + "x" * (3 + n) + '"')
    t = threading.Thread(target=_answer_queue, args=(qdir, ans, stop, seen))
    t.start()
    try:
        status = asyncio.run(ctl.run(install_signals=False))
    finally:
        stop.set(); t.join()
        ctl.store.close()
    assert status == "completed"
    extra = [q for q in ctl.db.programs.values() if q.rationale == "extra seed"]
    assert len(extra) == 1 and extra[0].status == "evaluated" and extra[0].island_id == 1
    assert extra[0].id in ctl.db.islands[1].members
    assert ctl.db.best.scores["xcount"].value > 3 and seen
