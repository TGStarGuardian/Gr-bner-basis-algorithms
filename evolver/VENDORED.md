# Vendored evolver

`evolver/`, `tests/`, `docs/evolver/` and `examples/matmul-cpu/` are a snapshot of an AlphaEvolve-style
evolver (source commit `2466a4e84a09bf6d1913debe8784ba3614e0613e`), released here under this repository's
MIT licence.

Changes made in this repository:

- `SubagentClient` (`evolver/llm.py`, CLI flag `--subagent-queue DIR`): prompts go to `DIR/pending/<id>.json`
  and answers are read from `DIR/done/<id>.txt`, so proposals come from external agents instead of API calls.
- Extra Seeds (`problem.extra_seeds` in `problem.toml`): each extra Seed is evaluated as a Child of the main
  Seed on Island i+1, so Islands can start from different algorithms.
- Tests for both in `tests/test_extensions.py`.
