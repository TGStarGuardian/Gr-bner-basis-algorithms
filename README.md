# Gröbner basis algorithms

Searching for new Gröbner basis strategies and algorithms over GF(p) with LLM-guided evolution.

- [`PLAN.md`](PLAN.md): the research plan.
- [`docs/literature/survey.md`](docs/literature/survey.md): literature survey.
- `evolver/`: the evolution tool (see [`evolver/VENDORED.md`](evolver/VENDORED.md)).

```
python3 -m venv .venv && .venv/bin/pip install -e '.[test]'
.venv/bin/pytest
```
