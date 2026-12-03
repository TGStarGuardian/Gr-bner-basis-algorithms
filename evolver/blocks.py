"""Evolve block parsing, normalization hashing and builtin Features (spec §3.2, §5, §6.2)."""

from __future__ import annotations

import ast
import hashlib
import re
import textwrap
from dataclasses import dataclass

START = "EVOLVE-BLOCK-START"
END = "EVOLVE-BLOCK-END"
_NAME_RE = re.compile(re.escape(START) + r"[ \t]+([A-Za-z0-9_\-]+)")


class BlockError(Exception):
    pass


@dataclass
class EvolveBlock:
    name: str
    start_line: int      # index of the START marker line
    end_line: int        # index of the END marker line
    body_start: int      # char offset of first body char
    body_end: int        # char offset just past the last body char (start of END marker line)
    body: str


def parse_blocks(source: str) -> list[EvolveBlock]:
    lines = source.splitlines(keepends=True)
    blocks: list[EvolveBlock] = []
    offset = 0
    open_: tuple[str, int, int] | None = None  # name, line index, body_start
    unnamed = 0
    names: set[str] = set()
    for i, line in enumerate(lines):
        has_start = START in line
        has_end = END in line
        if has_start and has_end:
            raise BlockError(f"line {i + 1}: start and end marker on the same line")
        if has_start:
            if open_ is not None:
                raise BlockError(f"line {i + 1}: nested EVOLVE-BLOCK-START (blocks may not nest)")
            m = _NAME_RE.search(line)
            if m:
                name = m.group(1)
            else:
                unnamed += 1
                name = f"block{unnamed}"
                while name in names:
                    unnamed += 1
                    name = f"block{unnamed}"
            if name in names:
                raise BlockError(f"line {i + 1}: duplicate block name {name!r}")
            names.add(name)
            open_ = (name, i, offset + len(line))
        elif has_end:
            if open_ is None:
                raise BlockError(f"line {i + 1}: EVOLVE-BLOCK-END without a start")
            name, sline, bstart = open_
            blocks.append(EvolveBlock(name, sline, i, bstart, offset, source[bstart:offset]))
            open_ = None
        offset += len(line)
    if open_ is not None:
        raise BlockError(f"block {open_[0]!r} is not closed")
    if not blocks:
        raise BlockError("source contains no Evolve block (EVOLVE-BLOCK-START / EVOLVE-BLOCK-END)")
    return blocks


def replace_block_body(source: str, block: EvolveBlock, new_body: str) -> str:
    if new_body and not new_body.endswith("\n"):
        new_body += "\n"
    return source[:block.body_start] + new_body + source[block.body_end:]


def _normalize(text: str) -> str:
    out = []
    for line in text.splitlines():
        line = re.sub(r"[ \t]+", " ", line).rstrip()
        if line.strip():
            out.append(line)
    return "\n".join(out)


def blocks_hash(source: str) -> str:
    h = hashlib.sha256()
    for b in parse_blocks(source):
        h.update(b.name.encode() + b"\0" + _normalize(b.body).encode() + b"\0")
    return h.hexdigest()


def blocks_text(source: str) -> str:
    """The Evolve blocks only, with their markers, for showing to the LLM."""
    lines = source.splitlines(keepends=True)
    parts = []
    for b in parse_blocks(source):
        parts.append("".join(lines[b.start_line:b.end_line + 1]))
    return "\n".join(parts)


def total_block_lines(source: str) -> int:
    return sum(len(b.body.splitlines()) for b in parse_blocks(source))


_TOKEN_RE = re.compile(
    r"[A-Za-z_]\w*"                              # identifiers
    r"|\d+\.?\d*(?:[eE][-+]?\d+)?[fFuUlL]*"       # numbers
    r"|\.\d+(?:[eE][-+]?\d+)?"
    r"|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'"    # string literals count as one token
    r"|<<=|>>=|\*\*=|//=|->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||\+=|-=|\*=|/=|%=|&=|\|=|\^=|::|\*\*|//"
    r"|[^\s\w]"                                   # any other single symbol
)
_COMMENT_RE = re.compile(r"//[^\n]*|/\*.*?\*/|#[^\n]*", re.S)


def complexity(source: str, is_python: bool) -> float:
    total = 0
    for b in parse_blocks(source):
        if is_python:
            try:
                tree = ast.parse(textwrap.dedent(b.body))
                total += sum(1 for _ in ast.walk(tree))
                continue
            except SyntaxError:
                pass
        body = b.body if is_python else _COMMENT_RE.sub(" ", b.body)
        total += len(_TOKEN_RE.findall(body))
    return float(total)


def length(source: str) -> float:
    return float(sum(len(re.sub(r"\s", "", b.body)) for b in parse_blocks(source)))
