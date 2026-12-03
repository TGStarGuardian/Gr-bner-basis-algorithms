# The engine and the rules

Goal of this search: a Gröbner basis strategy or algorithm that does **less arithmetic work** than the
Seed, is **correct for every input** (not just the training set), and is **different from what is already
published**. A human mathematician will later have to explain and prove the winner correct, so ideas
that are simple to state and justify are worth more than opaque tuning.

## Setting
- Coefficients in GF(p), p < 2^31 (training uses p = 2^31 − 1). Monomial order: grevlex.
- Inputs: zero- and positive-dimensional ideals (Katsura, Cyclic, Eco, Noon, critical-point systems,
  random dense quadratic and cubic systems, MinRank minors). Evaluation also uses larger sizes,
  other primes and unseen families, so do not specialise to instance names, sizes or the prime.
- Your code is linked with a fixed driver that calls `gb::groebner(F)` and then reduces the returned
  basis; the result must equal the reduced Gröbner basis computed by msolve, on every instance.

## Fitness
`ops_ratio` = geometric mean, over the training instances, of (field operations of this program) /
(field operations of the Seed). Lower is better. A field operation is one `+`, `-`, `*` or `inv()` on
`Fp` values; the count includes the driver's final reduction of your output. Wall time is reported
(`time_ratio`) but not optimised; a program slower than the limit per instance fails.

## API available from `gb.hpp` (fixed, already included)
- `Fp`: field element. `+ - *`, unary `-`, `.inv()`, `.is_zero()`, `.is_one()`, `Fp::zero()`, `Fp::one()`.
- `Mon`: exponent vector `e[0..NV-1]` (uint8) and total degree `deg`. `NV` = number of variables.
  `cmp(a,b)` (grevlex, +1 if a > b), `<`, `>`, `==`, `a*b`, `divides(a,b)` (a | b), `quo(b,a)` (b/a),
  `lcm(a,b)`, `coprime(a,b)`, `var_mon(i)`, `MonHash` for unordered containers.
- `Poly` = `std::vector<Term>`, `Term{Mon m; Fp c;}`, terms strictly decreasing, no zero coefficients.
  `lm(f)`, `lc(f)`, `deg(f)`, `make_monic(f)`, `mul_mon(f,m)`, `mul_term(f,m,c)`,
  `sub_mul(a,c,m,b)` = a − c·m·b, `spoly(f,g)`, `reduce_full(f, G)` (full reduction, first divisor in G).
- Counters you may update for reporting: `C.pairs_created`, `C.pairs_processed`, `C.zero_reductions`,
  `note_matrix(rows, cols, nnz)`.
- Standard library containers and algorithms.

## Forbidden inside Evolve blocks (checked by a lint step; the program fails)
The `%` operator; `raw_*` / `Raw`; touching `C.mul`, `C.add`, `C.inv` or assigning `C`; preprocessor
directives; `memcpy`/`memset`/`reinterpret_cast`/`union`/`asm`; files, processes, threads, `exit`,
`abort`, `getenv`; `namespace`. Doing coefficient arithmetic outside `Fp` would bypass the counters and
counts as cheating; so does detecting particular inputs.
