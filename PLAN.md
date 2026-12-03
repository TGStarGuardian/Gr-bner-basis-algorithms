# Plan: evolving Gröbner basis algorithms

Goal: discover, by LLM-guided evolutionary search, a Gröbner basis strategy or algorithm that beats the
baselines and is different enough from prior work to publish in the Journal of Symbolic Computation.
Literature basis: [`docs/literature/survey.md`](docs/literature/survey.md).

## 1. Scope

- Coefficient field GF(p), p < 2^31. Train with p = 2^31−1; test also with 65521 and 2^30+3.
- Monomial order: grevlex.
- Ideals: zero-dimensional and positive-dimensional.
- Exact computation: "precision" means correctness, a hard pass/fail gate against a reference reduced GB
  (msolve / Singular). Never a score.

## 2. Two tracks, run in parallel

### Track A: a new strategy inside a known framework (150 proposals)

Our own compact C++ engine over GF(p), written from the papers (Groebner.jl's design used as a reference
only; no GPL code copied). Two Evolver runs, each with its own seed:

| Run | Seed | Evolve blocks | Proposals |
|---|---|---|---|
| A-sig | GVW-style signature-based algorithm | signature order, rewrite rule, pair order (Eder–Faugère classes), reduction batch size | 80 |
| A-f4 | F4 | pair batch selection (which pairs per round, how many), reducer choice in symbolic preprocessing, pivot / column order, interreduction timing | 70 |

Buchberger pair selection is not evolved (already covered by Peifer 2020, Mojsilović 2023, Shafiq/England
2026); their random-ideal data is used as an extra comparison benchmark.

### Track C: a new algorithm family (100 proposals)

The Evolve block is the whole algorithm (polynomials in, reduced GB out). Five seeds spread across
islands, using a multi-seed extension added to the vendored Evolver:
Buchberger + Gebauer–Möller + sugar; Lazard/XL Macaulay elimination; GVW; Janet involutive completion;
M4GB-style cache of tail-reduced multiples.

Novelty pressure: a feature "structural distance from every seed", plus a reviewer subagent that tags top
programs as known / variant of X / new every 30 proposals, and near-copies are penalised.

### Checkpoint

After 30 proposals per track, stop and check that fitness is moving before spending the rest.

## 3. Proposals: subagents, no API calls

A `SubagentClient` in `evolver/llm.py` writes each prompt to `queue/<id>.prompt` and blocks until
`queue/<id>.response` exists. The orchestrating Claude session dispatches subagents to answer prompts in
batches of 4–8. The Evolver's database, islands, sampling and migration are unchanged.

## 4. Evaluation

Stages for every candidate:

1. **build**: compile.
2. **correctness**: reduced GB must equal the reference on every training instance (pass/fail).
3. **work**: deterministic counters on the training set.
4. **benchmark**: wall time and peak memory (reported, not optimised during evolution).

- **Fitness (tracks A and C):** geometric mean over training instances of
  (field operations in reduction) / (seed's field operations), minimised.
- **Secondary scores:** reductions to zero, max matrix size (rows, cols, nnz), number of rounds, max degree,
  wall time, peak memory.
- **Hard limits:** fail if > 3× seed wall time or > 2 GB.
- **Features (track A):** code complexity, reductions-to-zero ratio.
- Evolution runs in this cloud workspace (work counts are noise-free). Final paper timings run
  single-threaded on one rented Vast.ai CPU instance (via Elaichi), versions pinned. Budget cap: $30.

## 5. Dataset

Sizes calibrated so the msolve baseline takes 0.05–5 s (train) and 5–600 s (test).

| Split | Contents |
|---|---|
| Train | Katsura 6–10, Cyclic 5–7, Eco 8–11, Noon 4–7, cp_d_3_n_4–6, small MinRank, random dense quadratic (square: zero-dim; underdetermined: positive-dim) |
| Validation | next size of each training family (used for elite re-evaluation and final selection) |
| Test: size | Katsura 11–13, Cyclic 8–9, Eco 12–14, Noon 8–9, larger critical-point systems |
| Test: held-out families | Reimer, Henrion, mayr42, SIAN / StructuralIdentifiability models (Cholera, Goodwin, HIV2, NF-κB, SEIRP), larger MinRank |
| Test: primes | all of the above with 65521 and 2^30+3 |
| Comparison | Peifer and Shafiq random-ideal distributions |

Sources: msolve examples, the Groebner.jl benchmark suite, SymbolicData. Instances are frozen as files with
checksums before evolution starts; the test set is not looked at until the end.

## 6. Baselines

Primary: msolve, Groebner.jl, Singular. Appendix: openF4. Not included: Maple FGb and Magma (closed source).

## 7. Novelty

- Closest work: Anderson et al. 2026, "Agentic Computational Algebra" (arXiv:2611.16073), which evolves
  how problems are reformulated around msolve, not algorithm internals.
- Our claim: readable strategies inside F4 / signature algorithms, correct by construction, evaluated on
  held-out real benchmarks against msolve and Groebner.jl, plus a fixed cost measure, and beating earlier
  ML results on their own data.
- Reviewer-subagent tagging every 30 proposals; a fresh literature search for the final strategy.

## 8. Paper

- Venue: JSC (Elsevier `elsarticle`). ISSAC 2027 only if the January result is strong and the
  human-written analysis clearly dominates (ISSAC 2027's AI policy is strict).
- LaTeX in `paper/`; figures generated by scripts from result files.
- Structure: problem and prior strategies; the discovered strategy as pseudocode with correctness and
  termination arguments; short methods section on the evolution; benchmarks (work counts and time vs.
  baseline strategies, msolve, Groebner.jl, Singular, on held-out families); ablation; track C as a
  separate paper if it produces something, otherwise a negative-results section.
- AI-use disclosure as Elsevier requires. A human coauthor checks the final proofs.

## 9. Repository

- `evolver/`: vendored snapshot of the evolver (MIT), plus `SubagentClient` and multi-seed support.
- `engine/`: C++ GF(p) Gröbner engine (F4, signature-based, track C seeds).
- `problems/groebner-strategy-sig/`, `problems/groebner-strategy-f4/`, `problems/groebner-free/`:
  Problem directories (`problem.toml`, Stages, Background).
- `data/`: frozen instances with checksums.
- `paper/`, `docs/`.
- Branches: setup on `main`; `track-a` and `track-c` for evolution runs, merged at checkpoints.
- Run results and best programs stay out of this public repo until the paper is drafted (kept in private
  storage).
