# Track A, F4 framework

The Seed is F4 with Gebauer–Möller pair updates: each round selects pairs, builds the matrix of their
multiples, adds reducer rows by symbolic preprocessing, eliminates, and adds the new rows' polynomials
to the basis.

Evolve blocks: `select_pairs` (which pending pairs go into this round), `choose_reducer` (which basis
element reduces a monomial in symbolic preprocessing), `row_order` (order in which non-pivot rows are
reduced; reduced rows become pivots), `after_round` (optional post-processing of new elements).

Already published (so not new by themselves): the normal strategy (all pairs of minimal lcm degree),
sugar strategy, limiting the number of pairs per round, choosing the reducer with the fewest terms or
the most recently added, interreduction of new elements. Learned pair selection in Buchberger's
algorithm (Peifer et al. 2020 and follow-ups) is also published. Field operations in F4 come from
the elimination: fewer rows, sparser reducers and fewer zero rows mean less work.
