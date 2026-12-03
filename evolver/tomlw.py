"""Minimal TOML writer for config.lock.toml (stdlib has a reader only)."""

from __future__ import annotations

import json
import math
from typing import Any


def _val(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if math.isinf(v):
            return "inf" if v > 0 else "-inf"
        if math.isnan(v):
            return "nan"
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_val(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{_key(k)} = {_val(x)}" for k, x in v.items()) + " }"
    raise TypeError(f"cannot write {type(v).__name__} to TOML")


def _key(k: str) -> str:
    return k if k.replace("_", "").replace("-", "").isalnum() else json.dumps(k)


def dumps(data: dict[str, Any]) -> str:
    out: list[str] = []
    scalars = {k: v for k, v in data.items() if not isinstance(v, dict)
               and not (isinstance(v, list) and v and all(isinstance(x, dict) for x in v))}
    for k, v in scalars.items():
        if v is not None:
            out.append(f"{_key(k)} = {_val(v)}")
    for k, v in data.items():
        if isinstance(v, dict):
            out.append(f"\n[{_key(k)}]")
            for kk, vv in v.items():
                if vv is not None:
                    out.append(f"{_key(kk)} = {_val(vv)}")
        elif isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
            for item in v:
                out.append(f"\n[[{_key(k)}]]")
                for kk, vv in item.items():
                    if vv is not None:
                        out.append(f"{_key(kk)} = {_val(vv)}")
    return "\n".join(out).lstrip("\n") + "\n"
