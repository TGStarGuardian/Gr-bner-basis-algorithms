# Track C, a new algorithm

The whole of `groebner()` is one Evolve block: any algorithm is allowed as long as it returns a
Gröbner basis of the input ideal (the driver reduces it). The run starts from five different Seeds on
different Islands: Buchberger with Gebauer–Möller and sugar (the reference for ops_ratio), Lazard/XL
Macaulay elimination, GVW (signatures), Janet involutive completion, and an M4GB-style reductor cache.

The aim is a new kind of algorithm, not a re-tuned copy of a known one: a feature measures distance
from all five Seeds and keeps unusual lineages alive. Combining ideas across families (for example
signatures with a reductor cache, or involutive division inside a matrix algorithm) is welcome if the
result is still correct for every input and does fewer field operations.
