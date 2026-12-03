"""Stage runners: subprocess, Docker, LLM judge (spec §3.4, §3.5, §9.4)."""

from __future__ import annotations

import asyncio
import json
import os
import re
import resource
import signal
import time
from dataclasses import dataclass
from pathlib import Path

from .blocks import blocks_text
from .config import RunConfig, StageSpec
from .llm import LLMClient, LLMError, LLMRequest, complete_with_retry
from .program import Program, now_iso
from .scores import FEEDBACK_MAX, Score, StageResult, parse_result_json

STREAM_KEEP = 64 * 1024


@dataclass
class StageContext:
    program: Program
    stage: StageSpec
    attempt: int
    workdir: Path
    program_file: Path        # absolute path of the source inside the workdir
    out_dir: Path             # programs/<id>/stages/
    seed_scores_path: Path | None


def apply_pass_if(stage: StageSpec, passed: bool, scores: dict[str, Score], feedback: str) -> tuple[bool, str]:
    if not passed:
        return passed, feedback
    for cond in stage.pass_if:
        s = scores.get(cond.score)
        if s is None:
            return False, (f"pass_if '{cond.text}' failed: Score {cond.score!r} was not reported\n" + feedback)[:FEEDBACK_MAX]
        if not cond.holds(s.value):
            return False, (f"pass_if '{cond.text}' failed: {cond.score} = {s.value:.6g}\n" + feedback)[:FEEDBACK_MAX]
    return passed, feedback


def _env(ctx: StageContext, workdir: Path, program_file: Path, result: Path, seed_scores: Path | None) -> dict:
    env = {
        "EVOLVER_PROGRAM": str(program_file),
        "EVOLVER_RESULT": str(result),
        "EVOLVER_STAGE": ctx.stage.name,
        "EVOLVER_PROGRAM_ID": ctx.program.id,
        "EVOLVER_ATTEMPT": str(ctx.attempt),
        "EVOLVER_WORKDIR": str(workdir),
    }
    if seed_scores is not None:
        env["EVOLVER_SEED_SCORES"] = str(seed_scores)
    return env


def _finish(ctx: StageContext, rc: int | None, stdout: bytes, stderr: bytes, timed_out: bool,
            result_path: Path, t0: float, started: str) -> StageResult:
    dur = time.monotonic() - t0
    base = ctx.out_dir / f"{ctx.stage.name}.{ctx.attempt}"
    base.with_suffix(base.suffix + ".stdout").write_bytes(stdout[-STREAM_KEEP:])
    base.with_suffix(base.suffix + ".stderr").write_bytes(stderr[-STREAM_KEEP:])
    err_tail = stderr.decode("utf-8", "replace")[-FEEDBACK_MAX:]
    mk = lambda passed, scores, fb: StageResult(ctx.stage.name, ctx.attempt, passed, scores, fb, dur, rc, started)
    if timed_out:
        return mk(False, {}, f"timed out after {ctx.stage.timeout_s:g} s")
    if rc != 0:
        return mk(False, {}, err_tail or f"exit code {rc}")
    if not result_path.is_file():
        return mk(False, {}, ("result file not written\n" + err_tail)[:FEEDBACK_MAX])
    try:
        passed, scores, fb = parse_result_json(json.loads(result_path.read_text()))
    except (ValueError, json.JSONDecodeError) as e:
        return mk(False, {}, (f"invalid result file: {e}\n" + err_tail)[:FEEDBACK_MAX])
    passed, fb = apply_pass_if(ctx.stage, passed, scores, fb)
    return mk(passed, scores, fb)


async def _run_process(argv_or_cmd, *, shell: bool, cwd: Path | None, env: dict, timeout: float,
                       memory_limit_mb: int | None, kill_cmd: list[str] | None = None):
    def preexec():
        os.setsid()
        if memory_limit_mb:
            lim = memory_limit_mb * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (lim, lim))

    full_env = {**os.environ, **env}
    if shell:
        proc = await asyncio.create_subprocess_shell(
            argv_or_cmd, cwd=cwd, env=full_env, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, stdin=asyncio.subprocess.DEVNULL, preexec_fn=preexec)
    else:
        proc = await asyncio.create_subprocess_exec(
            *argv_or_cmd, cwd=cwd, env=full_env, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, stdin=asyncio.subprocess.DEVNULL, preexec_fn=preexec)

    def kill():
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        if kill_cmd:
            try:
                import subprocess
                subprocess.run(kill_cmd, capture_output=True, timeout=30)
            except Exception:  # noqa: BLE001
                pass

    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
        return proc.returncode, out, err, False
    except asyncio.TimeoutError:
        kill()
        try:
            out, err = await asyncio.wait_for(proc.communicate(), 10)
        except asyncio.TimeoutError:
            out, err = b"", b""
        return proc.returncode, out, err, True
    except asyncio.CancelledError:
        kill()
        raise


class SubprocessRunner:
    async def run(self, ctx: StageContext) -> StageResult:
        result = ctx.out_dir / f"{ctx.stage.name}.{ctx.attempt}.json"
        result.unlink(missing_ok=True)
        env = _env(ctx, ctx.workdir, ctx.program_file, result, ctx.seed_scores_path)
        t0, started = time.monotonic(), now_iso()
        rc, out, err, to = await _run_process(ctx.stage.command, shell=True, cwd=ctx.workdir, env=env,
                                              timeout=ctx.stage.timeout_s,
                                              memory_limit_mb=ctx.stage.memory_limit_mb)
        return _finish(ctx, rc, out, err, to, result, t0, started)


class DockerRunner:
    """Runs the command in a fresh container; the Program directory is mounted at the same path."""

    def __init__(self, cfg: RunConfig):
        self.image = cfg.raw["isolation"]["image"]
        self.network = cfg.raw["isolation"]["network"]

    async def run(self, ctx: StageContext) -> StageResult:
        result = ctx.out_dir / f"{ctx.stage.name}.{ctx.attempt}.json"
        result.unlink(missing_ok=True)
        env = _env(ctx, ctx.workdir, ctx.program_file, result, ctx.seed_scores_path)
        name = f"evolver-{ctx.program.id}-{ctx.stage.name}-{ctx.attempt}-{os.getpid()}"
        prog_dir = ctx.out_dir.parent
        argv = ["docker", "run", "--rm", "--name", name, "-v", f"{prog_dir}:{prog_dir}", "-w", str(ctx.workdir),
                "--user", f"{os.getuid()}:{os.getgid()}"]
        if ctx.seed_scores_path is not None:
            argv += ["-v", f"{ctx.seed_scores_path}:{ctx.seed_scores_path}:ro"]
        if not self.network:
            argv += ["--network", "none"]
        if ctx.stage.memory_limit_mb:
            argv += ["--memory", f"{ctx.stage.memory_limit_mb}m"]
        for k, v in env.items():
            argv += ["-e", f"{k}={v}"]
        argv += [self.image, "sh", "-c", ctx.stage.command]
        t0, started = time.monotonic(), now_iso()
        rc, out, err, to = await _run_process(argv, shell=False, cwd=None, env={}, timeout=ctx.stage.timeout_s,
                                              memory_limit_mb=None, kill_cmd=["docker", "kill", name])
        return _finish(ctx, rc, out, err, to, result, t0, started)


JUDGE_SYSTEM = """You are a strict code reviewer acting as one Stage of an automated Evaluator.
Judge the code against the rubric. Answer with JSON only, in exactly this form:
{"score": <number between 0 and 1>, "justification": "<one short paragraph>"}"""


class LLMJudgeRunner:
    def __init__(self, cfg: RunConfig, client: LLMClient, on_call=None):
        self.cfg = cfg
        self.client = client
        self.on_call = on_call   # callback(program_id, model_id, LLMResponse | None, error | None)

    async def run(self, ctx: StageContext) -> StageResult:
        st = ctx.stage
        t0, started = time.monotonic(), now_iso()
        rubric = (self.cfg.problem_dir / st.rubric).read_text()
        user = f"# Rubric\n{rubric}\n\n# Code (Evolve blocks)\n```\n{blocks_text(ctx.program.source)}\n```"
        req = LLMRequest(st.model, JUDGE_SYSTEM, user, 1000, 0.0)
        mk = lambda passed, scores, fb: StageResult(st.name, ctx.attempt, passed, scores, fb[-FEEDBACK_MAX:],
                                                    time.monotonic() - t0, None, started)
        try:
            resp = await complete_with_retry(self.client, req)
        except LLMError as e:
            if self.on_call:
                self.on_call(ctx.program.id, st.model, None, str(e))
            if e.kind == "auth":
                raise
            return mk(False, {}, f"judge call failed: {e}")
        if self.on_call:
            self.on_call(ctx.program.id, st.model, resp, None)
        m = re.search(r"\{.*\}", resp.text, re.S)
        try:
            data = json.loads(m.group(0)) if m else None
            score = float(data["score"])
            just = str(data.get("justification", ""))
        except (TypeError, ValueError, KeyError, json.JSONDecodeError):
            return mk(False, {}, f"judge answer could not be parsed: {resp.text[:500]}")
        score = min(1.0, max(0.0, score))
        scores = {st.score: Score(score)}
        passed, fb = apply_pass_if(st, True, scores, just)
        ctx.out_dir.joinpath(f"{st.name}.{ctx.attempt}.json").write_text(
            json.dumps({"passed": passed, "scores": {st.score: score}, "feedback": just}, indent=1))
        return mk(passed, scores, fb)
