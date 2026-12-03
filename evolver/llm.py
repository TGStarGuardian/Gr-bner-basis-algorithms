"""LLM layer: client protocol, Anthropic adapter, scripted fake, model router (spec §12, ADR 0001)."""

from __future__ import annotations

import asyncio
import json
import os
import random
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

from .config import ModelSpec


@dataclass
class LLMRequest:
    model_id: str
    system: str           # cacheable prefix
    user: str
    max_output_tokens: int
    temperature: float


@dataclass
class LLMResponse:
    text: str
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    cost_usd: float
    latency_s: float


class LLMError(Exception):
    """kind: 'retryable' (rate limit / server), 'auth' (stop the Run), 'other'."""

    def __init__(self, message: str, kind: str = "other"):
        super().__init__(message)
        self.kind = kind


class LLMClient(Protocol):
    async def complete(self, request: LLMRequest) -> LLMResponse: ...


def load_dotenv(*dirs: Path) -> None:
    """Read ANTHROPIC_API_KEY from a .env file if it is not already in the environment."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return
    for d in dirs:
        f = Path(d) / ".env"
        if f.is_file():
            for line in f.read_text().splitlines():
                line = line.strip()
                if line.startswith("export "):
                    line = line[7:]
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    if k.strip() == "ANTHROPIC_API_KEY":
                        os.environ["ANTHROPIC_API_KEY"] = v.strip().strip("'\"")
                        return


class AnthropicClient:
    def __init__(self, models: list[ModelSpec]):
        try:
            import anthropic
        except ImportError as e:
            raise LLMError("the 'anthropic' package is not installed (pip install anthropic)", "auth") from e
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise LLMError("ANTHROPIC_API_KEY is not set", "auth")
        self._anthropic = anthropic
        self.client = anthropic.AsyncAnthropic(max_retries=0)
        self.models = {m.id: m for m in models}

    async def complete(self, request: LLMRequest) -> LLMResponse:
        a = self._anthropic
        t0 = time.monotonic()
        # Note: `temperature` is not sent. Current models reject sampling parameters (Opus 5.5: any value;
        # Haiku 5.5: non-default values) and the SDK no longer accepts them. LLMRequest keeps the field
        # for providers that still support it.
        kwargs = dict(model=request.model_id, max_tokens=request.max_output_tokens,
                      messages=[{"role": "user", "content": request.user}])
        if request.system:
            kwargs["system"] = [{"type": "text", "text": request.system,
                                 "cache_control": {"type": "ephemeral"}}]
        try:
            msg = await self.client.messages.create(**kwargs)
        except (a.AuthenticationError, a.PermissionDeniedError) as e:
            raise LLMError(f"authentication failed: {e}", "auth") from e
        except (a.RateLimitError, a.InternalServerError, a.APIConnectionError, a.APITimeoutError) as e:
            raise LLMError(str(e), "retryable") from e
        except a.APIStatusError as e:
            kind = "retryable" if e.status_code >= 500 or e.status_code == 529 else "other"
            raise LLMError(str(e), kind) from e
        u = msg.usage
        if msg.stop_reason == "refusal":
            cat = getattr(getattr(msg, "stop_details", None), "category", None)
            raise LLMError(f"model refused the request (category: {cat})", "other")
        # thinking blocks (on by default for current models) are skipped; only the answer text is used
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        cached = getattr(u, "cache_read_input_tokens", 0) or 0
        written = getattr(u, "cache_creation_input_tokens", 0) or 0
        spec = self.models[request.model_id]
        cost = spec.cost(u.input_tokens, u.output_tokens, cached, written)
        return LLMResponse(text, u.input_tokens + cached + written, u.output_tokens, cached, cost,
                           time.monotonic() - t0)


class FakeLLMClient:
    """Returns scripted responses (spec §13).

    `responses` is a list whose items are strings, callables(request) -> str, or LLMError instances
    (raised). When the script is exhausted, `default` is returned (or raised).
    """

    def __init__(self, responses: list | None = None, default: str | Callable | LLMError = "",
                 models: list[ModelSpec] | None = None, delay_s: float = 0.0,
                 tokens: tuple[int, int] = (1000, 200)):
        self.responses = list(responses or [])
        self.default = default
        self.models = {m.id: m for m in (models or [])}
        self.delay_s = delay_s
        self.tokens = tokens
        self.requests: list[LLMRequest] = []
        self._i = 0

    @classmethod
    def from_file(cls, path: str | Path, models: list[ModelSpec]) -> "FakeLLMClient":
        data = json.loads(Path(path).read_text())
        if isinstance(data, dict):
            return cls(data.get("responses", []), data.get("default", ""), models, data.get("delay_s", 0.0))
        return cls(data, "", models)

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if self.delay_s:
            await asyncio.sleep(self.delay_s)
        item = self.responses[self._i] if self._i < len(self.responses) else self.default
        self._i += 1
        if isinstance(item, LLMError):
            raise item
        text = item(request) if callable(item) else item
        if isinstance(text, LLMError):
            raise text
        tin, tout = self.tokens
        spec = self.models.get(request.model_id)
        cost = spec.cost(tin, tout) if spec else 0.0
        return LLMResponse(text, tin, tout, 0, cost, self.delay_s)


class SubagentClient:
    """Hands each request to an external agent through a directory queue; no API calls.

    For every request it writes ``<queue>/pending/<id>.json`` (``id``, ``model``, ``system``, ``user``,
    ``max_output_tokens``) and waits until ``<queue>/done/<id>.txt`` exists; that file's text is the
    proposal. Writers should create the answer under another name and rename it into place. The agent
    may also write ``<queue>/done/<id>.error`` to fail the request (kind "other").

    Token counts are estimated (4 characters per token) and the cost is 0: whoever answers the queue
    pays for it outside Evolver.
    """

    def __init__(self, queue_dir: str | Path, poll_s: float = 1.0, timeout_s: float = 0.0):
        self.dir = Path(queue_dir)
        self.pending = self.dir / "pending"
        self.done = self.dir / "done"
        self.pending.mkdir(parents=True, exist_ok=True)
        self.done.mkdir(parents=True, exist_ok=True)
        self.poll_s = poll_s
        self.timeout_s = timeout_s
        self._n = 0

    def _new_id(self) -> str:
        while True:
            self._n += 1
            rid = f"{time.strftime('%Y%m%dT%H%M%S')}-{os.getpid()}-{self._n:05d}"
            if not (self.pending / f"{rid}.json").exists():
                return rid

    async def complete(self, request: LLMRequest) -> LLMResponse:
        rid = self._new_id()
        t0 = time.monotonic()
        body = {"id": rid, "model": request.model_id, "system": request.system, "user": request.user,
                "max_output_tokens": request.max_output_tokens}
        tmp = self.pending / f".{rid}.json.tmp"
        tmp.write_text(json.dumps(body, indent=1))
        tmp.rename(self.pending / f"{rid}.json")
        ans, err = self.done / f"{rid}.txt", self.done / f"{rid}.error"
        while True:
            if ans.exists():
                text = ans.read_text()
                break
            if err.exists():
                (self.pending / f"{rid}.json").unlink(missing_ok=True)
                raise LLMError(f"subagent reported an error: {err.read_text()[:500]}", "other")
            if self.timeout_s and time.monotonic() - t0 > self.timeout_s:
                (self.pending / f"{rid}.json").unlink(missing_ok=True)
                raise LLMError(f"no answer to {rid} within {self.timeout_s:.0f} s", "other")
            await asyncio.sleep(self.poll_s)
        (self.pending / f"{rid}.json").unlink(missing_ok=True)
        tin = (len(request.system) + len(request.user)) // 4
        return LLMResponse(text, tin, len(text) // 4, 0, 0.0, time.monotonic() - t0)


class ModelRouter:
    def __init__(self, models: list[ModelSpec], rng: random.Random):
        self.models = [m for m in models if m.weight > 0]
        self.rng = rng

    def pick(self) -> str:
        return self.rng.choices([m.id for m in self.models], weights=[m.weight for m in self.models])[0]


async def complete_with_retry(client: LLMClient, request: LLMRequest, attempts: int = 5,
                              base_delay: float = 1.0, max_delay: float = 60.0,
                              sleep=asyncio.sleep) -> LLMResponse:
    """Retry rate-limit and server errors with exponential backoff (1 s doubling to 60 s)."""
    delay = base_delay
    for i in range(attempts):
        try:
            return await client.complete(request)
        except LLMError as e:
            if e.kind != "retryable" or i == attempts - 1:
                raise
            await sleep(min(delay, max_delay))
            delay *= 2
    raise AssertionError("unreachable")
