"""Parsing and applying LLM Proposals (spec §10)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .blocks import START, END, BlockError, parse_blocks, replace_block_body

EDIT_RE = re.compile(
    r"^<{7} SEARCH[ \t]*\n(.*?)^={7}[ \t]*\n(.*?)^>{7} REPLACE[ \t]*$", re.M | re.S)
REWRITE_RE = re.compile(
    r"^<{7} BLOCK[ \t]+([^\s]+)[ \t]*\n(.*?)^>{7} BLOCK[ \t]*$", re.M | re.S)
FENCE_OPEN_RE = re.compile(r"^\s*```[\w+\-]*[ \t]*\n")
FENCE_CLOSE_RE = re.compile(r"\n?```[ \t]*\n?\s*$")

EDITS_SYNTAX = """\
Answer with one or more SEARCH/REPLACE edits, exactly in this form:

<<<<<<< SEARCH
exact lines copied from the current program (inside one Evolve block)
=======
the lines that replace them
>>>>>>> REPLACE

Each SEARCH text must appear exactly once in the program, lie entirely inside one Evolve block
and must not include the EVOLVE-BLOCK marker lines. Edits are applied in order."""

REWRITE_SYNTAX = """\
Answer with a full rewrite of one Evolve block, exactly in this form:

<<<<<<< BLOCK <block-name>
the complete new contents of the block (without the EVOLVE-BLOCK marker lines)
>>>>>>> BLOCK

Replace <block-name> with the block's name ({names}). Everything outside the block stays as it is."""


class ProposalError(Exception):
    pass


@dataclass
class AppliedProposal:
    source: str
    format: str       # "edits" | "rewrite"
    rationale: str


def _strip_one_newline(s: str) -> str:
    return s[:-1] if s.endswith("\n") else s


def _strip_fences(body: str) -> str:
    m = FENCE_OPEN_RE.match(body)
    if m and FENCE_CLOSE_RE.search(body[m.end():]):
        inner = body[m.end():]
        inner = FENCE_CLOSE_RE.sub("\n", inner)
        return inner
    return body


def _strip_echoed_markers(source: str, block, body: str) -> str:
    """LLMs often repeat the block's own marker lines around a rewrite. An exact echo of the
    unchanged markers is removed; any other marker text is still rejected afterwards."""
    lines = source.splitlines()
    start, end = lines[block.start_line].strip(), lines[block.end_line].strip()
    blines = body.splitlines(keepends=True)
    s_idx = [i for i, l in enumerate(blines) if l.strip() == start]
    e_idx = [i for i, l in enumerate(blines) if l.strip() == end]
    if len(s_idx) != 1 or len(e_idx) != 1 or s_idx[0] >= e_idx[0]:
        return body
    i, j = s_idx[0], e_idx[0]

    def norm(ls):
        return [re.sub(r"\s+", " ", l).strip() for l in ls if l.strip()]
    # whatever the model repeated around the markers must be the unchanged fixed code
    src_before, src_after = norm(lines[:block.start_line]), norm(lines[block.end_line + 1:])
    got_before, got_after = norm(blines[:i]), norm(blines[j + 1:])
    if got_before and src_before[-len(got_before):] != got_before:
        raise ProposalError("the rewrite changes code outside the Evolve block (before it)")
    if got_after and src_after[:len(got_after)] != got_after:
        raise ProposalError("the rewrite changes code outside the Evolve block (after it)")
    return "".join(blines[i + 1:j])


def _check_no_markers(text: str) -> None:
    if START in text or END in text:
        raise ProposalError("the Proposal may not add or change EVOLVE-BLOCK marker lines")


def apply_proposal(parent_source: str, response: str) -> AppliedProposal:
    edits = list(EDIT_RE.finditer(response))
    rewrites = list(REWRITE_RE.finditer(response))
    if not edits and not rewrites:
        raise ProposalError("no SEARCH/REPLACE edits or BLOCK rewrite found in the response")

    source = parent_source
    try:
        blocks = parse_blocks(source)
    except BlockError as e:
        raise ProposalError(f"parent has invalid Evolve blocks: {e}") from e
    names = [b.name for b in blocks]

    for m in rewrites:
        name = m.group(1)
        body = _strip_fences(m.group(2))
        cur = {b.name: b for b in parse_blocks(source)}
        if name in cur:
            body = _strip_echoed_markers(source, cur[name], body)
        _check_no_markers(body)
        if name not in cur:
            raise ProposalError(f"unknown block name {name!r} (blocks: {', '.join(names)})")
        source = replace_block_body(source, cur[name], body)

    for n, m in enumerate(edits, 1):
        search = _strip_one_newline(m.group(1))
        replace = _strip_one_newline(m.group(2))
        if not search.strip():
            raise ProposalError(f"edit {n}: empty SEARCH text")
        _check_no_markers(search)
        _check_no_markers(replace)
        count = source.count(search)
        if count == 0:
            raise ProposalError(f"edit {n}: SEARCH text not found in the program")
        if count > 1:
            raise ProposalError(f"edit {n}: SEARCH text found {count} times; it must be unique")
        pos = source.index(search)
        end = pos + len(search)
        inside = [b for b in parse_blocks(source) if b.body_start <= pos and end <= b.body_end]
        if not inside:
            raise ProposalError(f"edit {n}: SEARCH text is not entirely inside one Evolve block")
        source = source[:pos] + replace + source[end:]

    try:
        new_names = [b.name for b in parse_blocks(source)]
    except BlockError as e:
        raise ProposalError(f"result has invalid Evolve blocks: {e}") from e
    if new_names != names:
        raise ProposalError("the Proposal changed the set of Evolve blocks")

    rationale = REWRITE_RE.sub("", EDIT_RE.sub("", response)).strip()
    fmt = "rewrite" if rewrites and not edits else ("edits" if edits and not rewrites else "mixed")
    return AppliedProposal(source=source, format=fmt, rationale=rationale)
