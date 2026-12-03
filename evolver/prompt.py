"""Prompt construction from a Jinja template (spec §8)."""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

import jinja2

from .blocks import blocks_text, parse_blocks, total_block_lines
from .config import RunConfig
from .program import Program
from .proposal import EDITS_SYNTAX, REWRITE_SYNTAX
from .sampler import SampleContext

DEFAULT_VARIANTS = [
    "Look for the single biggest bottleneck and remove it.",
    "Improve memory access patterns and data locality.",
    "Consider a different algorithm or a restructuring of the computation, not just micro-optimizations.",
    "Exploit the hardware better: vectorization, parallelism, or avoiding redundant work.",
    "Combine the best ideas from the inspiration programs into the current program.",
    "Make a bold change: if the current approach has a ceiling, try a fundamentally different one.",
]

LANGS = {".c": "c", ".h": "c", ".cc": "cpp", ".cpp": "cpp", ".cu": "cuda", ".py": "python", ".rs": "rust",
         ".go": "go", ".java": "java", ".js": "javascript", ".ts": "typescript", ".jl": "julia"}

CHARS_PER_TOKEN = 4


@dataclass
class RenderedPrompt:
    system: str
    user: str
    template_version: str
    output_format: str

    @property
    def text(self) -> str:
        return f"=== SYSTEM ===\n{self.system}\n\n=== USER ===\n{self.user}\n"


def _fmt(x: float | None) -> str:
    if x is None:
        return "n/a"
    return f"{x:.6g}"


class PromptBuilder:
    def __init__(self, cfg: RunConfig, rng: random.Random):
        self.cfg = cfg
        self.rng = rng
        tpath = cfg.raw["prompt"]["template"]
        if tpath:
            self.template_text = (cfg.problem_dir / tpath).read_text()
        else:
            self.template_text = resources.files("evolver").joinpath("templates/default.j2").read_text()
        self.env = jinja2.Environment(undefined=jinja2.StrictUndefined, keep_trailing_newline=True,
                                      trim_blocks=False)
        self.template = self.env.from_string(self.template_text)
        self.template_hash = hashlib.sha256(self.template_text.encode()).hexdigest()[:12]
        self.variants = cfg.raw["prompt"]["instruction_variants"] or DEFAULT_VARIANTS
        self.background = self._load_background()
        self.lang = LANGS.get(cfg.source_path.suffix, "")
        f = cfg.raw["fitness"]
        self.score_name = f["score"]
        self.direction = f["direction"]

    def _load_background(self) -> str:
        parts = []
        for b in self.cfg.raw["problem"]["background"]:
            parts.append(f"## {b}\n{(self.cfg.problem_dir / b).read_text()}")
        text = "\n\n".join(parts)
        limit = self.cfg.raw["prompt"]["background_max_tokens"] * CHARS_PER_TOKEN
        if len(text) > limit:
            text = text[:limit] + "\n[... background truncated ...]"
        return text

    def choose_format(self, parent: Program) -> str:
        p = self.cfg.raw["proposals"]
        if total_block_lines(parent.source) < p["full_rewrite_below_lines"]:
            return "rewrite"
        return "rewrite" if self.rng.random() < p["full_rewrite_rate"] else "edits"

    def _speedup_text(self, p: Program) -> str:
        if p.speedup is None:
            return ""
        s = f"{p.speedup:.3g}× vs the Seed"
        if self.score_name and self.score_name in p.scores:
            s += f", {self.score_name} = {_fmt(p.scores[self.score_name].value)}"
        return s

    def _scores(self, p: Program) -> list[str]:
        out = []
        for name, s in sorted(p.scores.items()):
            t = f"{name} = {_fmt(s.value)}"
            if s.stderr is not None:
                t += f" ± {_fmt(s.stderr)}"
            out.append(t)
        return out

    def render(self, ctx: SampleContext, output_format: str | None = None) -> RenderedPrompt:
        parent = ctx.parent
        fmt = output_format or self.choose_format(parent)
        names = [b.name for b in parse_blocks(parent.source)]
        syntax = EDITS_SYNTAX if fmt == "edits" else REWRITE_SYNTAX.format(names=", ".join(names))
        vi = self.rng.randrange(len(self.variants))

        insp = []
        for i, p in enumerate(ctx.inspirations):
            insp.append({"title": f"Program {p.id}", "failed": False, "blocks": blocks_text(p.source),
                         "fitness_text": _fmt(p.fitness), "speedup_text": self._speedup_text(p),
                         "scores": self._scores(p)[:6]})
        self.rng.shuffle(insp)
        if ctx.failed_sibling is not None:
            s = ctx.failed_sibling
            fr = s.failing_result()
            insp.append({"title": f"Program {s.id} (an earlier change to this same program)", "failed": True,
                         "failed_stage": fr.stage if fr else "apply",
                         "feedback": (fr.feedback if fr else s.failure_reason) or "(no feedback)",
                         "blocks": blocks_text(s.source)})

        feedback = [{"stage": r.stage, "text": r.feedback.strip()} for r in parent.stage_results
                    if r.feedback and r.feedback.strip()]
        vars_ = {
            "problem": {"name": self.cfg.raw["problem"]["name"],
                        "description": self.cfg.raw["problem"]["description"].strip()},
            "background": self.background,
            "parent": {"id": parent.id, "source": parent.source.rstrip("\n"), "lang": self.lang,
                       "fitness_text": _fmt(parent.fitness), "speedup_text": self._speedup_text(parent),
                       "scores": self._scores(parent), "feedback": feedback, "block_names": names},
            "inspirations": insp,
            "output_format": {"name": fmt, "syntax": syntax},
            "instruction": self.variants[vi],
        }
        if "system" in self.template.blocks and "user" in self.template.blocks:
            c = self.template.new_context(vars_)
            system = "".join(self.template.blocks["system"](c)).strip()
            c = self.template.new_context(vars_)
            user = "".join(self.template.blocks["user"](c)).strip()
        else:
            system, user = "", self.template.render(**vars_).strip()
        return RenderedPrompt(system, user, f"{self.template_hash}:{vi}", fmt)
