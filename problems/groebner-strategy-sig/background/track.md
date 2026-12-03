# Track A, signature-based framework

The Seed is a GVW/sGB-style signature algorithm. Labelled polynomials (signature, polynomial);
J-pairs are processed one signature at a time; for each signature the canonical rewriter's multiple
is reduced by *regular* top reductions (reducer signature strictly smaller). Results reducing to zero
become syzygy signatures; Koszul syzygies are added as elements arrive.

Evolve blocks: `module_order` (sig_less), `rewriter` (choose_rewriter), `pair_order` (pair_before),
`reduction` (find_reducer / regular_reduce).

Known correctness conditions (Eder–Faugère survey, JSC 2017): sig_less must be a module monomial order
compatible with multiplication (a < b implies t·a < t·b); the classical proof processes J-pairs in
increasing signature order; any rewrite order works if it is a total order on the candidates that is
used consistently; reductions must be regular (or singular reductions must be handled specially).
Breaking these can still be correct on many inputs; the Evaluator checks every result.

Already published (so not new by themselves): position-over-term, term-over-position, the Schreyer
order (compare t·lm(f_i) first), degree-compatible POT; rewrite orders "latest added" and "minimal
leading monomial" (GVW) and "ratio" sig/lm (Roune–Stillman); signature F4 batching (F5 matrix version).
Fewer field operations come from fewer and cheaper reductions: fewer J-pairs surviving the criteria,
reductions to zero avoided, reducers chosen so that the result stays sparse, tail reductions that pay
for themselves.
