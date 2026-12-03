"""Loading and validating problem.toml (spec §3.3, §14)."""

from __future__ import annotations

import copy
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .blocks import parse_blocks, BlockError


class ConfigError(Exception):
    pass


REQUIRED = object()
UNSET = None

# section -> key -> default.  REQUIRED marks mandatory keys.
SCHEMA: dict[str, dict[str, Any]] = {
    "problem": {
        "name": REQUIRED,
        "description": REQUIRED,
        "source": REQUIRED,
        "background": [],
        "seed": UNSET,
        "extra_seeds": [],
    },
    "fitness": {
        "score": UNSET,
        "direction": UNSET,
        "function": UNSET,
        "margin": 0.0,
        "z": 2.0,
    },
    "islands": {
        "count": 4,
        "migration_interval": 50,
        "migrants": 2,
        "reset_interval": 0,
    },
    "sampling": {
        "exploit": 0.7,
        "explore": 0.2,
        "global_top": 0.1,
        "global_top_k": 5,
        "temperature": 1.0,
        "inspirations_top": 2,
        "inspirations_distant": 2,
        "include_failed_sibling": True,
    },
    "proposals": {
        "full_rewrite_rate": 0.1,
        "full_rewrite_below_lines": 30,
    },
    "llm": {
        "max_concurrent_calls": 4,
        "max_output_tokens": 8000,
        "temperature": 1.0,
        "max_pending_children": UNSET,
    },
    "prompt": {
        "template": UNSET,
        "instruction_variants": UNSET,
        "background_max_tokens": 20000,
    },
    "budget": {
        "max_evaluations": 500,
        "max_cost_usd": 20.0,
        "max_wall_clock_h": 0,
        "target_fitness": UNSET,
        "plateau_evaluations": 0,
    },
    "reevaluation": {
        "enabled": False,
        "top_k": 3,
        "runs": 1,
    },
    "isolation": {
        "backend": "subprocess",
        "image": UNSET,
        "network": False,
        "keep_workdirs": False,
    },
}

FEATURE_KEYS = {"name", "source", "intervals", "boundaries"}
STAGE_KEYS = {
    "name", "command", "kind", "timeout_s", "resources", "pass_if", "reevaluate",
    "memory_limit_mb", "rubric", "score", "model",
}
MODEL_KEYS = {
    "id", "weight", "input_usd_per_mtok", "output_usd_per_mtok",
    "cache_read_usd_per_mtok", "cache_write_usd_per_mtok",
}
TOP_LEVEL = set(SCHEMA) | {"features", "stages", "models", "resources"}

PASS_IF_RE = re.compile(
    r"^\s*([A-Za-z0-9_.\-]+)\s*(<=|>=|==|!=|<|>)\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*$"
)
NAME_RE = re.compile(r"^[A-Za-z0-9_\-]+$")


@dataclass
class PassIf:
    score: str
    op: str
    number: float
    text: str

    def holds(self, value: float) -> bool:
        return {
            "<": value < self.number,
            "<=": value <= self.number,
            ">": value > self.number,
            ">=": value >= self.number,
            "==": value == self.number,
            "!=": value != self.number,
        }[self.op]


@dataclass
class StageSpec:
    name: str
    command: str | None
    kind: str  # "command" or "llm_judge"
    timeout_s: float
    resources: dict[str, int]
    pass_if: list[PassIf]
    reevaluate: bool
    memory_limit_mb: int | None
    rubric: str | None = None
    score: str | None = None
    model: str | None = None


@dataclass
class FeatureSpec:
    name: str
    source: str  # builtin:complexity | builtin:length | score:<name>
    intervals: int = 10
    boundaries: list[float] | None = None

    @property
    def score_name(self) -> str | None:
        return self.source[len("score:"):] if self.source.startswith("score:") else None


@dataclass
class ModelSpec:
    id: str
    weight: float
    input_usd_per_mtok: float
    output_usd_per_mtok: float
    cache_read_usd_per_mtok: float | None = None
    cache_write_usd_per_mtok: float | None = None

    def cost(self, input_tokens: int, output_tokens: int, cached_tokens: int = 0,
             cache_write_tokens: int = 0) -> float:
        cr = self.cache_read_usd_per_mtok if self.cache_read_usd_per_mtok is not None else self.input_usd_per_mtok
        cw = self.cache_write_usd_per_mtok if self.cache_write_usd_per_mtok is not None else self.input_usd_per_mtok
        return (input_tokens * self.input_usd_per_mtok + output_tokens * self.output_usd_per_mtok
                + cached_tokens * cr + cache_write_tokens * cw) / 1e6


@dataclass
class RunConfig:
    problem_dir: Path
    raw: dict[str, Any]  # fully resolved dict (defaults filled in)
    stages: list[StageSpec]
    features: list[FeatureSpec]
    models: list[ModelSpec]
    resources: dict[str, int]
    warnings: list[str] = field(default_factory=list)

    # convenient accessors
    def __getattr__(self, item):  # section access: cfg.budget["max_evaluations"]
        raw = self.__dict__.get("raw")
        if raw is not None and item in raw:
            return raw[item]
        raise AttributeError(item)

    @property
    def source_path(self) -> Path:
        return self.problem_dir / self.raw["problem"]["source"]

    @property
    def seed_source(self) -> str:
        return self.source_path.read_text()

    @property
    def extra_seed_sources(self) -> list[str]:
        """Additional Seeds (multi-seed extension): each starts on its own Island after the main Seed."""
        return [(self.problem_dir / x).read_text() for x in self.raw["problem"]["extra_seeds"]]

    def model(self, model_id: str) -> ModelSpec:
        for m in self.models:
            if m.id == model_id:
                return m
        raise KeyError(model_id)

    def max_pending_children(self) -> int:
        v = self.raw["llm"]["max_pending_children"]
        if v:
            return int(v)
        first = self.stages[0]
        caps = [self.resources[r] for r in first.resources] if first.resources else [self.resources["local"]]
        return 2 * max(1, min(caps))


def _check_type(where: str, value: Any, default: Any) -> None:
    if default is REQUIRED or default is UNSET:
        return
    if isinstance(default, bool):
        ok = isinstance(value, bool)
    elif isinstance(default, (int, float)):
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    elif isinstance(default, str):
        ok = isinstance(value, str)
    elif isinstance(default, list):
        ok = isinstance(value, list)
    else:
        ok = True
    if not ok:
        raise ConfigError(f"{where}: expected {type(default).__name__}, got {value!r}")


def resolve(data: dict[str, Any]) -> dict[str, Any]:
    """Validate keys and fill in defaults. Unknown keys are an error."""
    data = copy.deepcopy(data)
    for key in data:
        if key not in TOP_LEVEL:
            raise ConfigError(f"unknown top-level key [{key}]")
    out: dict[str, Any] = {}
    for section, keys in SCHEMA.items():
        given = data.get(section, {})
        if not isinstance(given, dict):
            raise ConfigError(f"[{section}] must be a table")
        for k in given:
            if k not in keys:
                raise ConfigError(f"unknown key {section}.{k}")
        sec = {}
        for k, default in keys.items():
            if k in given:
                _check_type(f"{section}.{k}", given[k], default)
                sec[k] = given[k]
            elif default is REQUIRED:
                raise ConfigError(f"missing required key {section}.{k}")
            else:
                sec[k] = copy.deepcopy(default)
        out[section] = sec
    out["resources"] = dict(data.get("resources", {}))
    out["features"] = list(data.get("features", []))
    out["stages"] = list(data.get("stages", []))
    out["models"] = list(data.get("models", []))
    return out


def load_config(problem_dir: str | os.PathLike, data: dict[str, Any] | None = None) -> RunConfig:
    problem_dir = Path(problem_dir).resolve()
    if data is None:
        path = problem_dir / "problem.toml"
        if not path.exists():
            raise ConfigError(f"{path} not found")
        try:
            data = tomllib.loads(path.read_text())
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"problem.toml: {e}") from e
    raw = resolve(data)
    return build_config(problem_dir, raw)


def build_config(problem_dir: Path, raw: dict[str, Any]) -> RunConfig:
    warnings: list[str] = []
    p = raw["problem"]
    if not NAME_RE.match(p["name"]):
        raise ConfigError("problem.name may only contain letters, digits, '_' and '-'")
    src = problem_dir / p["source"]
    if not src.is_file():
        raise ConfigError(f"problem.source {p['source']!r} not found")
    try:
        parse_blocks(src.read_text())
    except BlockError as e:
        raise ConfigError(f"{p['source']}: {e}") from e
    for b in p["background"]:
        if not (problem_dir / b).is_file():
            raise ConfigError(f"background file {b!r} not found")
    for xs in p["extra_seeds"]:
        xp = problem_dir / xs
        if not xp.is_file():
            raise ConfigError(f"problem.extra_seeds: {xs!r} not found")
        try:
            parse_blocks(xp.read_text())
        except BlockError as e:
            raise ConfigError(f"{xs}: {e}") from e

    # fitness
    f = raw["fitness"]
    if f["function"]:
        if f["score"] or f["direction"]:
            raise ConfigError("give either fitness.function or fitness.score/direction, not both")
        if ":" not in f["function"]:
            raise ConfigError("fitness.function must look like 'file.py:function'")
        fpath = problem_dir / f["function"].split(":", 1)[0]
        if not fpath.is_file():
            raise ConfigError(f"fitness function file {fpath.name!r} not found")
    else:
        if not f["score"] or not f["direction"]:
            raise ConfigError("fitness.score and fitness.direction are required unless fitness.function is set")
        if f["direction"] not in ("minimize", "maximize"):
            raise ConfigError("fitness.direction must be 'minimize' or 'maximize'")
    if f["margin"] < 0 or f["z"] < 0:
        raise ConfigError("fitness.margin and fitness.z must be >= 0")

    # resources
    resources = {}
    for name, cap in raw["resources"].items():
        if name == "local":
            raise ConfigError("resource 'local' is implicit and may not be declared")
        if not isinstance(cap, int) or isinstance(cap, bool) or cap < 1:
            raise ConfigError(f"resources.{name} must be a positive integer")
        resources[name] = cap
    resources["local"] = os.cpu_count() or 1

    # features
    feats = raw["features"]
    if not 1 <= len(feats) <= 3:
        raise ConfigError("between 1 and 3 [[features]] are required")
    features: list[FeatureSpec] = []
    seen = set()
    for fe in feats:
        unknown = set(fe) - FEATURE_KEYS
        if unknown:
            raise ConfigError(f"unknown key(s) in [[features]]: {sorted(unknown)}")
        if "name" not in fe or "source" not in fe:
            raise ConfigError("each feature needs name and source")
        if fe["name"] in seen:
            raise ConfigError(f"duplicate feature name {fe['name']!r}")
        seen.add(fe["name"])
        s = fe["source"]
        if s not in ("builtin:complexity", "builtin:length") and not (s.startswith("score:") and len(s) > 6):
            raise ConfigError(f"feature source {s!r} must be builtin:complexity, builtin:length or score:<name>")
        if "intervals" in fe and "boundaries" in fe:
            raise ConfigError(f"feature {fe['name']}: give intervals or boundaries, not both")
        bounds = fe.get("boundaries")
        if bounds is not None:
            if not bounds or sorted(bounds) != list(bounds):
                raise ConfigError(f"feature {fe['name']}: boundaries must be a non-empty ascending list")
            intervals = len(bounds) + 1
        else:
            intervals = int(fe.get("intervals", 10))
            if intervals < 1:
                raise ConfigError("feature intervals must be >= 1")
        features.append(FeatureSpec(fe["name"], s, intervals, [float(b) for b in bounds] if bounds else None))
        fe.setdefault("intervals", intervals)

    # models
    if not raw["models"]:
        raise ConfigError("at least one [[models]] entry is required")
    models = []
    for m in raw["models"]:
        unknown = set(m) - MODEL_KEYS
        if unknown:
            raise ConfigError(f"unknown key(s) in [[models]]: {sorted(unknown)}")
        if "id" not in m:
            raise ConfigError("each model needs an id")
        for k in ("input_usd_per_mtok", "output_usd_per_mtok"):
            if k not in m:
                raise ConfigError(f"model {m['id']}: {k} is required (cost is tracked and capped)")
        m.setdefault("weight", 1.0)
        if m["weight"] < 0:
            raise ConfigError("model weight must be >= 0")
        models.append(ModelSpec(**m))
    if sum(m.weight for m in models) <= 0:
        raise ConfigError("model weights must sum to a positive number")

    # stages
    if not raw["stages"]:
        raise ConfigError("at least one [[stages]] entry is required")
    stages: list[StageSpec] = []
    names = set()
    judge_scores = set()
    for st in raw["stages"]:
        unknown = set(st) - STAGE_KEYS
        if unknown:
            raise ConfigError(f"unknown key(s) in [[stages]]: {sorted(unknown)}")
        name = st.get("name")
        if not name or not NAME_RE.match(name):
            raise ConfigError("each stage needs a name of letters, digits, '_' or '-'")
        if name in names:
            raise ConfigError(f"duplicate stage name {name!r}")
        names.add(name)
        kind = st.get("kind", "command")
        if kind not in ("command", "llm_judge"):
            raise ConfigError(f"stage {name}: kind must be 'command' or 'llm_judge'")
        if kind == "command" and not st.get("command"):
            raise ConfigError(f"stage {name}: command is required")
        if kind == "llm_judge":
            for k in ("rubric", "score", "model"):
                if not st.get(k):
                    raise ConfigError(f"stage {name}: llm_judge stages need {k}")
            if not (problem_dir / st["rubric"]).is_file():
                raise ConfigError(f"stage {name}: rubric {st['rubric']!r} not found")
            if st["model"] not in {m.id for m in models}:
                raise ConfigError(f"stage {name}: model {st['model']!r} must be listed in [[models]] (for pricing)")
            judge_scores.add(st["score"])
        res = dict(st.get("resources", {}))
        for r, n in res.items():
            if r not in resources:
                raise ConfigError(f"stage {name}: unknown resource {r!r}")
            if not isinstance(n, int) or n < 1 or n > resources[r]:
                raise ConfigError(f"stage {name}: resources.{r} must be between 1 and its capacity {resources[r]}")
        pass_if = []
        for cond in st.get("pass_if", []):
            mm = PASS_IF_RE.match(cond)
            if not mm:
                raise ConfigError(f"stage {name}: bad pass_if {cond!r} (want '<score> <op> <number>')")
            pass_if.append(PassIf(mm.group(1), mm.group(2), float(mm.group(3)), cond.strip()))
        timeout = st.get("timeout_s", 600)
        if timeout <= 0:
            raise ConfigError(f"stage {name}: timeout_s must be > 0")
        st.setdefault("timeout_s", timeout)
        st.setdefault("reevaluate", False)
        st.setdefault("kind", kind)
        stages.append(StageSpec(
            name=name, command=st.get("command"), kind=kind, timeout_s=float(timeout),
            resources=res, pass_if=pass_if, reevaluate=bool(st.get("reevaluate", False)),
            memory_limit_mb=st.get("memory_limit_mb"), rubric=st.get("rubric"),
            score=st.get("score"), model=st.get("model"),
        ))

    # sampling
    s = raw["sampling"]
    if min(s["exploit"], s["explore"], s["global_top"]) < 0 or s["exploit"] + s["explore"] + s["global_top"] <= 0:
        raise ConfigError("sampling.exploit/explore/global_top must be >= 0 and not all zero")
    if s["temperature"] <= 0:
        raise ConfigError("sampling.temperature must be > 0")

    isl = raw["islands"]
    if isl["count"] < 1:
        raise ConfigError("islands.count must be >= 1")
    if isl["migration_interval"] < 1:
        raise ConfigError("islands.migration_interval must be >= 1")

    iso = raw["isolation"]
    if iso["backend"] not in ("subprocess", "docker"):
        raise ConfigError("isolation.backend must be 'subprocess' or 'docker'")
    if iso["backend"] == "docker" and not iso["image"]:
        raise ConfigError("isolation.image is required for the docker backend")

    pr = raw["prompt"]
    if pr["template"] and not (problem_dir / pr["template"]).is_file():
        raise ConfigError(f"prompt.template {pr['template']!r} not found")
    if not pr["template"] and (problem_dir / "prompt.j2").is_file():
        pr["template"] = "prompt.j2"

    if raw["llm"]["max_concurrent_calls"] < 1:
        raise ConfigError("llm.max_concurrent_calls must be >= 1")

    b = raw["budget"]
    if b["max_evaluations"] / isl["count"] < 100:
        warnings.append(
            f"max_evaluations / islands.count = {b['max_evaluations'] / isl['count']:.0f} < 100; "
            f"consider fewer Islands")

    return RunConfig(problem_dir=problem_dir, raw=raw, stages=stages, features=features,
                     models=models, resources=resources, warnings=warnings)
