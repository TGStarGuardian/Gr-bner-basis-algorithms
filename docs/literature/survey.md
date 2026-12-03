# Gröbner bases over GF(p), grevlex: literature survey for LLM-driven algorithm evolution

Scope: coefficient field GF(p), p < 2^31; grevlex; zero- and positive-dimensional ideals. Track A evolves a strategy inside a known framework (F4 or signature-based). Track C tries a new algorithm family. Survey date: 2026-12-03.

How to read the marks. "(not read in full)" means the entry rests on the abstract, the publisher record or my background knowledge of the paper, not on its methods and results sections. Entries without the mark were read through a full-text account (methods and results tables). Every DOI was resolved against Crossref; arXiv records were pulled from the arXiv API. Licences marked "unverified" were not visible on a page I opened.

---

## 1. Annotated bibliography

### 1.1 Classical Buchberger, criteria and selection strategies

**Buchberger 1965 thesis (English translation 2006).** [Buchberger 2006](https://doi.org/10.1016/j.jsc.2005.09.007) (not read in full). The original algorithm: repeatedly form S-polynomials of pairs, reduce them, and add non-zero remainders. Key result: termination and the S-pair criterion for being a Gröbner basis. Implementation: every CAS; for experiments, a few hundred lines of Python.

**Buchberger 1979, chain/product criteria.** [Buchberger 1979](https://doi.org/10.1007/3-540-09519-5_52) (not read in full). Introduces the coprime ("product") criterion and the chain criterion that skip S-pairs known to reduce to zero. Key result: large savings in useless reductions with no loss of correctness.

**Gebauer–Möller 1988.** [Gebauer 1988](https://doi.org/10.1016/s0747-7171%2888%2980048-8) (not read in full). The standard "installation" of the Buchberger criteria as a pair-update procedure (the B_k, M, F rules) applied whenever a polynomial is added. Key result: an efficient, now universal way to apply the criteria; used by msolve, Groebner.jl and the RL papers below. Implementation: msolve (C, GPLv2), Groebner.jl (Julia, GPL-2.0).

**Giovini, Mora, Niesi, Robbiano, Traverso 1991, sugar strategy.** [Giovini 1991](https://doi.org/10.1145/120694.120701) (not read in full). Defines the "sugar" of a pair as the degree it would have had in the homogenised computation and selects pairs by lowest sugar, which mimics the homogeneous (degree-by-degree) behaviour for inhomogeneous input. Key result: robust improvement over the normal strategy on non-homogeneous benchmarks; it is still the default baseline in learned-selection papers. Implementation: CoCoA, Singular (GPL, unverified).

**Normal strategy (Buchberger 1985).** No primary paper was retrieved in this session; the normal strategy (choose the pair with the smallest lcm in the term order) is described in Buchberger's 1985 survey chapter and is the base selection in Gebauer–Möller-style implementations. Treat as background.

**Traverso 1996, Hilbert-driven Buchberger.** [Traverso 1996](https://doi.org/10.1006/jsco.1996.0056) (not read in full). When the Hilbert function of the ideal is known (e.g. from a GB in another order or from a modular computation), pairs in a degree can be skipped once the expected number of leading terms in that degree is reached. Key result: large savings for order conversion and for homogeneous problems. Relevant to track A as a cheap "stopping rule" signal.

**Bigatti, Caboara, Robbiano 2011, inhomogeneous GBs.** [Bigatti 2011](https://doi.org/10.1016/j.jsc.2010.10.002) (not read in full). Compares homogenisation-based strategies (sugar, Hilbert-driven, weighted gradings) for inhomogeneous input. Useful as a catalogue of hand-designed selection heuristics against which evolved heuristics should be compared.

**Mora–Robbiano 1988, Gröbner fan.** [Mora 1988](https://doi.org/10.1016/s0747-7171%2888%2980042-7) (not read in full). The set of term orders partitions into finitely many cones with the same reduced GB. Background for the Gröbner walk, dynamic algorithms and learned monomial orders.

### 1.2 Linear-algebra methods (Macaulay matrices, F4 and descendants)

**Lazard 1983.** [Lazard 1983](https://doi.org/10.1007/3-540-12868-9_99) (not read in full). Shows that a GB can be read off from Gaussian elimination on Macaulay matrices (all monomial multiples of the generators up to a degree). Key result: reduces GB computation to linear algebra; foundation for F4 and XL.

**Courtois, Klimov, Patarin, Shamir 2000, XL.** [Courtois 2000](https://doi.org/10.1007/3-540-45539-6_27) (not read in full). eXtended Linearization: multiply all equations by all monomials up to a degree and linearise. It is aimed at overdetermined systems from cryptanalysis. Key result: subexponential claims for highly overdetermined systems; later analyses show XL is essentially a redundant version of F4/Macaulay-matrix GB. Implementation: various research codes.

**Faugère 1999, F4.** [Faugère 1999](https://doi.org/10.1016/S0022-4049%2899%2900005-5) (not read in full). Selects a batch of S-pairs (typically all of minimal degree), performs "symbolic preprocessing" to collect reducers for every monomial that appears, builds one sparse matrix, and reduces it by Gaussian elimination. Key result: orders-of-magnitude speed-ups over Buchberger; the template for every fast modern implementation. Implementations: msolve (C, GPLv2), Groebner.jl (Julia, GPL-2.0), openF4 (C++, GPL-3.0), Magma (proprietary), Maple FGb (proprietary), Sage teaching F4 ([Bigatti et al. 2025, arXiv:2509.03346](https://arxiv.org/abs/2509.03346), not read in full).

**Faugère–Lachartre 2010, structured Gaussian elimination.** [Faugère 2010](https://doi.org/10.1145/1837210.1837225) (not read in full). Exploits the shape of F4 matrices: reorder rows/columns into a 4-block (A B / C D) structure where A is known-pivot upper triangular, so most work is a triangular solve plus elimination of a small Schur complement. Key result: parallel elimination tailored to F4 matrices over GF(p).

**GBLA 2016.** [Boyer 2016](https://doi.org/10.1145/2930889.2930914), [arXiv:1602.06097](https://arxiv.org/abs/1602.06097) (not read in full). Open-source C library implementing and improving Faugère–Lachartre with "multiline" data structures and a new operation order. Key claimed result: up to 40% faster than GB reduction or Magma sequentially and scaling up to 26x on 32 cores. Licence GPLv2 (stated in abstract).

**Makarim–Stevens 2017, M4GB.** [Makarim 2017](https://doi.org/10.1145/3087604.3087638) (not read in full; abstract from CWI repository page). A Buchberger-style algorithm that keeps every computed tail-reduced multiple of basis polynomials and reuses it, processing one pair at a time instead of building large matrices. Key result: least CPU and memory against FGb, Magma and OpenF4 on dense Fukuoka MQ challenges; record solves of Type V up to 18 equations and Type VI up to 19. Implementation: m4gb (C++, GPL-3.0, "proof of concept", tuned to dense overdetermined systems).

**Hauke, Lamster, Lüftenegger, Rechberger 2022, M5GB.** [IACR ePrint 2022/987](https://eprint.iacr.org/2022/987) (not read in full). Combines signature criteria with M4GB's tail-reduced reductor cache. Claimed result: faster than a signature baseline in the same library (Mathic) on quadratic overdetermined systems. No DOI.

**msolve 2021.** [Berthomieu 2021](https://doi.org/10.1145/3452143.3465545), [arXiv:2104.03572](https://arxiv.org/abs/2104.03572). C library for zero-dimensional solving: F4 over GF(p) (p < 2^31) in grevlex, then sparse FGLM to lex, then real root isolation. F4 details: hashed exponent vectors with linear probing and 32-bit divisor masks, Gebauer–Möller pair updates, sparse/sparse-dense hybrid rows, sparsest-row pivots, an optional probabilistic linear algebra (random linear combinations of row blocks; false-zero chance about 1/p), AVX2 kernels for 31-bit primes, and a learn/apply "tracer" for multi-modular runs. Key result: single-prime F4 timings on par with Maple's FGb (e.g. Katsura-12 8.61 s vs 8.50 s; Noon-8 26.6 s vs 32.4 s), and overall solving orders of magnitude faster than Maple or Magma (Katsura-10 overall 43.7 s vs 1278 s Maple vs 82540 s Magma). Licence GPLv2.

**Groebner.jl 2023 and 2026.** [arXiv:2304.06935](https://arxiv.org/abs/2304.06935); tracing paper [arXiv:2607.06372](https://arxiv.org/abs/2607.06372) (ICMS 2026; the latter not read in full). Pure-Julia F4 over GF(p) (p < 2^64) and Q, specialised to grevlex. Normal selection with Gebauer–Möller, additive monomial hashing, division masks, packed exponents, 4-block matrix with sparsest-rows-first elimination, Steel-style probabilistic handling of zero rows, delayed modular reduction, and public learn/apply tracing. Key result (Table 4, GF(2^30+3), grevlex): within a small factor of msolve and Maple, often faster; e.g. Cyclic-9 259 s vs msolve 271 s vs Maple 341 s; Reimer-9 2044 s vs 4023 s vs 4199 s; OpenF4 is 5–20x slower and Singular much slower on most systems. Licence GPL-2.0. This is the most hackable near-SOTA F4 for evolution.

**openF4.** [GitHub nauotit/openf4](https://github.com/nauotit/openf4). C++ F4 library over prime fields with characteristic below 2^32 and binary extension fields. GPL-3.0. In the Groebner.jl benchmarks it is roughly an order of magnitude slower than msolve/Groebner.jl and runs out of memory on several systems.

**Magma F4 (Allan Steel).** [Steel's benchmark page (2004)](https://magma.maths.usyd.edu.au/users/allan/gb/) and [Magma handbook, Gröbner bases](https://magma.maths.usyd.edu.au/magma/handbook/text/62). Proprietary F4 with standard sparse F4 for GF(p), dense variants for GF(p^k) and HFE over GF(2), multi-threading over finite fields, and automatic GPU mode in the CUDA build. Public timings are old (GF(32003), Magma 2.11, 2004: Cyclic-9 in 1454 s, Cyclic-10 in 17.6 days). No recent open head-to-head with msolve/Groebner.jl was found in this session.

**Kouba, Neiger, Safey El Din 2026, F4 tracer complexity.** [arXiv:2603.16378](https://arxiv.org/abs/2603.16378) (not read in full). Precise complexity of F4-with-tracer for generic zero-dimensional grevlex ideals, assuming Moreno-Socías' conjecture, with an exact count of GB elements per degree for half the degrees. Useful as a theoretical yardstick: on generic (regular) input there is little room for selection heuristics, so evolution should target non-generic structure.

**Di Muzio–Semaev 2026, solving degree with Buchberger criteria.** [arXiv:2611.32456](https://arxiv.org/abs/2611.32456) (not read in full). Bounds the solving degree of linear-algebra GB algorithms that apply Buchberger's criteria by the degree of regularity. Context for "max degree reached" as a metric.

### 1.3 Signature-based algorithms

**Faugère 2002, F5.** [Faugère 2002](https://doi.org/10.1145/780506.780516) (not read in full). Attaches a module "signature" to each polynomial and processes pairs incrementally by signature, using the syzygy (F5) criterion and rewritten criterion to avoid reductions. Key result: no reductions to zero for regular sequences; record computations (e.g. Cyclic-10). Original code not public.

**Bardet, Faugère, Salvy 2015, F5 complexity.** [Bardet 2015](https://doi.org/10.1016/j.jsc.2014.09.025) (not read in full). Complexity of matrix-F5 for regular / semi-regular sequences via the degree of regularity. Standard reference for complexity of generic systems.

**Eder–Perry 2010, F5C.** [Eder 2010](https://doi.org/10.1016/j.jsc.2010.06.019) (not read in full). F5 variant that interreduces the intermediate basis between incremental steps, giving smaller bases and fewer pairs. Implemented in Singular (unverified licence, GPL).

**Albrecht–Perry 2010, F4/5.** [arXiv:1006.4933](https://arxiv.org/abs/1006.4933) (not read in full). Describes an algorithm that combines F4-style matrix reduction with F5 criteria, with a Sage study implementation. Early "signature F4" hybrid.

**Gao, Guan, Volny 2010, G2V; Gao, Volny, Wang 2015, GVW.** [Gao 2010](https://doi.org/10.1145/1837934.1837944), [Gao 2015](https://doi.org/10.1090/mcom/2969) (not read in full). Reformulates signature algorithms via "strong Gröbner bases" of the module of syzygies and pairs (u, v); GVW is short and has a clean correctness proof. Key result: competitive with F5 with a much simpler algorithm. Good track-C seed because a minimal GVW fits in roughly 200 lines.

**Arri–Perry 2011.** [Arri 2011](https://doi.org/10.1016/j.jsc.2011.05.004) (not read in full). "The F5 criterion revised": generalises F5 to arbitrary signature orders and selects, among pairs with equal signature, the one with minimal leading term ("Arri's criterion"). Key result: correctness for more orderings and rewriting choices.

**Eder–Perry 2011, signature framework.** [arXiv:1101.3589](https://arxiv.org/abs/1101.3589) (not read in full). A single Buchberger-style signature algorithm in which F5, G2V and others are different selection/rewriting strategies; analyses them theoretically and experimentally. This is the conceptual basis for treating signature strategies as pluggable heuristics.

**Sun–Wang 2011, generalised criterion.** [arXiv:1106.4918](https://arxiv.org/abs/1106.4918), [arXiv:1101.3382](https://arxiv.org/abs/1101.3382) (not read in full). A criterion parameterised by an admissible partial order on labelled polynomials that specialises to almost all existing signature criteria. Directly relevant: the partial order is a correctness-preserving "free parameter" that could be evolved.

**Galkin 2012.** [arXiv:1205.6050](https://arxiv.org/abs/1205.6050) (not read in full). A simple signature-based algorithm with short correctness proof, claimed on par with more complex variants. Alternative minimal seed.

**Roune–Stillman 2012, SB / MathicGB.** [Roune 2012](https://doi.org/10.1145/2442829.2442860), [arXiv:1206.6940](https://arxiv.org/abs/1206.6940) (not read in full). Engineering study of signature algorithms with new data structures (monomial ideals for criteria, reducer selection, queue design) also usable for Buchberger. Open-source C++ library (mathicgb; licence unverified).

**Eder–Roune 2013, signature rewriting.** [Eder 2013](https://doi.org/10.1145/2465506.2465522) (not read in full). Unifies rewrite criteria: for each signature exactly one element (the "rewriter") is reduced, and the choice rule (e.g. maximal vs minimal sig/lead ratio) is a strategy parameter. Key result: a framework in which F5, GVW, Arri are instances; the choice affects performance but not correctness.

**Eder 2014, zero-reduction prediction.** [arXiv:1404.0161](https://arxiv.org/abs/1404.0161) (not read in full). Discussion of how Buchberger criteria and signature criteria detect zero reductions and how they relate to syzygies.

**Eder–Faugère survey 2017.** [Eder 2017](https://doi.org/10.1016/j.jsc.2016.07.031), [arXiv:1404.1774](https://arxiv.org/abs/1404.1774) (not read in full). Classifies all signature variants by three orderings: the module (signature) order, the rewrite order, and the pair-processing order. It also shows that signatures arise naturally from linear-algebra (matrix) reduction. Key for track A: the three orderings are precisely the knobs to evolve.

**Sakata 2018, selective-full reduction.** [arXiv:1811.12663](https://arxiv.org/abs/1811.12663) (not read in full). Introduces a reduction strategy between top-only and full s-reduction. Example of a tunable reduction heuristic in signature algorithms.

**Lairez 2024, axioms for signature bases.** [Lairez 2024](https://doi.org/10.1016/j.jsc.2023.102275) (not read in full). Axiomatic theory separating correctness from algorithm, explicitly covering F4-style reduction and other settings. Useful for proving that an evolved strategy stays correct.

**Eder, Lairez, Mohr, Safey El Din 2023.** [Eder 2023](https://doi.org/10.1016/j.jsc.2023.02.001) (not read in full). Uses signature-based GB machinery to compute the nondegenerate locus (a positive-dimensional task) without saturation or decomposition. Shows that signature information is useful beyond speed.

**Berthomieu, Eder, Safey El Din 2022, F4SAT.** [arXiv:2202.13387](https://arxiv.org/abs/2202.13387) (not read in full). F4 variant for saturation ideals and sparse-FGLM for colon ideals; relevant to positive-dimensional workflows.

**Gopalakrishnan, Neiger, Safey El Din 2024.** [arXiv:2402.07353](https://arxiv.org/abs/2402.07353) (not read in full). New F5-type criteria from the Eagon–Northcott complex for determinantal/critical-point systems. Shows structure-specific criteria are still publishable.

**Lairez, Mohr, Ternier 2026, monomial divisibility diagrams.** [Lairez 2026](https://doi.org/10.1145/3815436.3815473), [arXiv:2601.05026](https://arxiv.org/abs/2601.05026) (not read in full). DAG data structure for monomial ideals, integrated into the signature GB code of AlgebraicSolving.jl to speed up criteria checks. ISSAC 2026. Indicates AlgebraicSolving.jl's `sig_groebner_basis` is the actively developed open signature implementation.

**AlgebraicSolving.jl.** [Documentation](https://algebraic-solving.github.io/groebner-bases). Julia package; `groebner_basis` runs F4 variants (char < 2^31, Q) in grevlex with options `la_option` (exact/probabilistic, sparse/sparse-dense) and `max_nr_pairs`; `sig_groebner_basis` computes signature GBs over GF(p), p < 2^31, with `mod_ord` = `:POT` or `:DPOT`. Licence: file present but not displayed (unverified).

### 1.4 Other families

**Involutive (Janet/Pommaret) bases.** [Gerdt–Blinkov 1998](https://doi.org/10.1016/s0378-4754%2897%2900127-4), [Gerdt 2005, arXiv:math/0501111](https://arxiv.org/abs/math/0501111), [Gerdt–Blinkov 2005, Janet-like bases](https://doi.org/10.1007/11555964_16), [Gerdt, Hashemi, Alizadeh 2013, involutive + F5 criterion, arXiv:1306.6811](https://arxiv.org/abs/1306.6811) (all not read in full). Completion to an involutive basis by prolongation along non-multiplicative variables, with involutive division restricting reducers; the reduced GB is a subset of the involutive basis. Claimed: experimentally competitive with Buchberger; GINV implementation (C++, licence unverified). Small, distinct completion strategy; a good track-C seed.

**Border bases.** [Kehrein–Kreuzer 2006](https://doi.org/10.1016/j.jpaa.2005.07.006) (not read in full). Order-ideal-based normal forms for zero-dimensional ideals, computed by repeated "L-stable span" expansion and linear algebra; numerically stabler than GBs and not tied to a term order. Implementation: CoCoA/ApCoCoA.

**FGLM and sparse FGLM.** [Faugère, Gianni, Lazard, Mora 1993](https://doi.org/10.1006/jsco.1993.1051); [Faugère–Mou 2011](https://doi.org/10.1145/1993886.1993908) and [JSC 2017](https://doi.org/10.1016/j.jsc.2016.07.025); [Berthomieu, Neiger, Safey El Din 2022](https://doi.org/10.1145/3476446.3535484) (all not read in full). Zero-dimensional change of order via multiplication matrices; the sparse variant uses Wiedemann/Berlekamp–Massey on sparse multiplication matrices; the 2022 work uses block-Krylov and polynomial matrix methods. Not a grevlex GB algorithm itself, but the second half of msolve's pipeline; out of scope for evolution unless the end goal is solving.

**Gröbner walk.** [Collart, Kalkbrener, Mall 1997](https://doi.org/10.1006/jsco.1996.0145) (not read in full). Converts a GB across the Gröbner fan by walking through cones, computing GBs of initial ideals at each wall. Positive-dimensional order conversion.

**Dynamic Gröbner bases.** [Caboara 1993](https://doi.org/10.1145/164081.164141), [Caboara–Perry 2014](https://doi.org/10.1007/s00200-014-0216-5) (not read in full). Change the term order during the computation (choosing leading terms via linear programs on the fly) to get a smaller basis. 2014 result: methods that cut the size and number of LPs so the overhead becomes worthwhile. Note: output is not a grevlex basis, so this falls outside the fixed-grevlex scope unless used as a preprocessing step.

**Tropical Gröbner bases.** [Chan–Maclagan 2018](https://doi.org/10.1090/mcom/3321), [Vaccon–Yokoyama 2017, tropical F5](https://doi.org/10.1145/3087604.3087630), [Vaccon, Verron, Yokoyama 2018, affine tropical F5](https://doi.org/10.1145/3208976.3209012) (all not read in full). GBs over valued fields that weight terms by the valuation; mainly for p-adic stability. Not directly relevant to GF(p) with the trivial valuation.

**Parallel and GPU.** Faugère–Lachartre and GBLA (above) parallelise the F4 linear algebra; Magma's F4 has multi-threading and an automatic CUDA GPU mode (handbook). Lesnoff, Berthomieu, Graillat, Mary ([HAL hal-04117304](https://hal.archives-ouvertes.fr/hal-04117304); JNCF 2023 abstract read) work on modular matrix multiplication on GPU for the sparse-FGLM step, not for F4 itself. No peer-reviewed open GPU F4 for GF(p) was found in this session; this is a gap but not the target here.

**Noncommutative F4 (context).** [Heisinger–Hofstadler 2025, f4ncgb, arXiv:2505.19304](https://arxiv.org/abs/2505.19304) (not read in full). Shows that msolve-style engineering transfers to free algebras.

### 1.5 Machine learning for Gröbner bases (and the closest LLM-agent work)

**Peifer, Stillman, Halpern-Leistner 2020 (ICML).** [PMLR v119](https://proceedings.mlr.press/v119/peifer20a), [arXiv:2005.01917](https://arxiv.org/abs/2005.01917). PPO agent chooses the next S-pair in Buchberger's algorithm (with Gebauer–Möller elimination and full tail reduction) on random binomial ideals "n-d-s uniform/weighted" over GF(32003), grevlex. Metric: number of polynomial additions. Baselines First, Degree, Normal, Sugar. Claimed: 20–40% fewer additions than the best classical strategy in its domain. Code: "deepgroebner" (GitHub; not opened). No F4, no standard benchmarks in the part read.

**Mojsilović, Peifer, Petrović 2023.** [Mojsilović 2023](https://doi.org/10.2140/involve.2023.16.227) (not read in full). Regression and neural networks predicting the number of polynomial additions of a Buchberger run from input features on random binomial/toric ideals; simple statistics beat expensive algebraic invariants.

**Jamshidi, Kang, Petrović 2023.** [arXiv:2302.05364](https://arxiv.org/abs/2302.05364) (not read in full). Neural regression for reduced-GB cardinality and maximum degree on random binomial ideals (r^2 = 0.401 vs 0.180 for linear regression). Public dataset.

**Kera, Ishihara, Kambe, Vaccon, Yokoyama 2024 (NeurIPS).** [NeurIPS 2024 proceedings](https://proceedings.neurips.cc/paper_files/paper/2024/hash/3a1de90699eec7d7f42c91d81f94af16-Abstract.html), [arXiv:2311.12904](https://arxiv.org/abs/2311.12904); workshop version [SCSS 2024, CEUR Vol-3754 paper 9](https://ceur-ws.org/Vol-3754/paper09.pdf) (read). Transformers map a generating set directly to a GB for zero-dimensional radical ideals in shape position, trained on data from a "backward" generator (random GB transformed by unimodular/Bruhat-type matrices). Accuracy above 90% over Q but 44.7–80% over GF(31); outputs not guaranteed correct. Library: CALT ([arXiv:2506.08600](https://arxiv.org/abs/2506.08600), not read in full).

**Kambe, Maeda, Vaccon 2025.** [arXiv:2504.12465](https://arxiv.org/abs/2504.12465) (not read in full). Proves the backward dataset generator is sufficiently general and extends it.

**Malhou, Perret, Lauter 2025/2026, HATSolver (ICLR 2026 per the ML survey).** [arXiv:2512.14722](https://arxiv.org/abs/2512.14722) (not read in full). Hierarchical attention transformers plus curriculum learning; claimed to handle up to 13 variables vs 5 in Kera et al. Still end-to-end prediction without correctness guarantee.

**Kera, Pelleriti, Ishihara, Zimmer, Pokutta 2025, Oracle Border Basis Algorithm.** [arXiv:2505.23696](https://arxiv.org/abs/2505.23696). A Transformer oracle predicts which expansions (variable x leading-term products) in the final stages of the border basis algorithm are worth reducing; the oracle may override at most k times before reverting, so output and termination are guaranteed. Fields F_7, F_31, F_127; n = 3–5. Claimed up to 3.5x speedup vs the improved BBA. **This is the closest "learned heuristic inside a correct algorithm" work for zero-dimensional ideals.**

**Bunch, Ergür, Golestani, Tong, Walewski, Zeytuncu 2026.** [arXiv:2602.02972](https://arxiv.org/abs/2602.02972). RL policy chooses a (weight) monomial order; reward from Groebner.jl F4 runs over F_32003 using the proxy −Σ n_cols·n_pairs·ln(deg) (Pearson r = −0.949 with runtime). Benchmarks: relative pose, triangulation, n-site phosphorylation, Wnt shuttle. Up to about 70% proxy-cost reduction vs grevlex; policies resist distillation into trees or formulas. Note: changes the order, so out of a fixed-grevlex scope, but it is the closest ML work on F4 cost.

**Shafiq, England, Sadeghimanesh, Zaidi 2026, Homogeneity Entropy.** [arXiv:2606.07321](https://arxiv.org/abs/2606.07321). A hand-designed S-pair selection by Shannon entropy of the S-polynomial's term-degree distribution, in a SymPy-based Buchberger with Gebauer–Möller. GF(32003) random systems: 3.6–12.4x faster than Degree/Normal/Sugar; on 94 PHCpack systems Sugar remains best (Entropy 38 timeouts vs Sugar 33). Wall-clock metric with 600 s timeout.

**Shafiq, England, Zaidi 2026, feature-engineered RL.** [arXiv:2611.34088](https://arxiv.org/abs/2611.34088). PPO over a 17-dimensional statistical feature vector of S-polynomials; five random distributions (3-5-10, 3-10-3, 3-10-10, 3-15-10, 4-5-10), GF(32003), grevlex. 41–53% less work than Degree on four distributions; beats retrained Peifer agent; no real benchmarks, no code release mentioned, no LLMs.

**Shafiq, England, Zaidi 2026, ML-in-computer-algebra survey.** [Shafiq 2026](https://doi.org/10.1145/3831699), [arXiv:2611.23361](https://arxiv.org/abs/2611.23361) (Gröbner section read). Its Gröbner section lists Peifer, Mojsilović, Kera (NeurIPS and border-basis oracle), HATSolver, ordering selection for vision templates, and a Nash-equilibria application. It does **not** mention LLMs, program synthesis, FunSearch or AlphaEvolve in the Gröbner context. Lists datasets: Frisco, PoSSo, SymbolicData, PHCpack, ODEbase.

**Anderson, Trager, Bowman, Xia, Soatto 2026, "Agentic Computational Algebra".** [arXiv:2611.16073](https://arxiv.org/abs/2611.16073). LLM agents solve polynomial systems with msolve/Sage/Singular/Macaulay2 by finding structure-exploiting reformulations; in a "compilation" regime an AutoHelix loop iteratively modifies a solver, evaluates on a dev set and keeps verified improvements (AlphaEvolve-like). Results: 103/108 systems solved vs 60 for direct msolve; compiled solvers 5.4x faster than an oracle pipeline on a quintic family, with about 11 h compile time. **No modification of GB internals** (pair selection, criteria): changes are at reformulation/pipeline level. **This is the closest existing work to "LLM evolves a GB strategy".**

**General LLM-evolution frameworks.** FunSearch: [Romera-Paredes 2023](https://doi.org/10.1038/s41586-023-06924-6) (not read in full). AlphaEvolve: [arXiv:2506.13131](https://arxiv.org/abs/2506.13131) (not read in full); math follow-up [Georgiev, Gómez-Serrano, Tao, Wagner 2025, arXiv:2511.02864](https://arxiv.org/abs/2511.02864) (67 problems in analysis, combinatorics, geometry, number theory; none on GBs per abstract). Open frameworks: OpenEvolve (used in [arXiv:2605.01120](https://arxiv.org/abs/2605.01120)), ShinkaEvolve [arXiv:2509.19349](https://arxiv.org/abs/2509.19349), CodeEvolve [arXiv:2510.14150](https://arxiv.org/abs/2510.14150), ThetaEvolve [arXiv:2511.23473](https://arxiv.org/abs/2511.23473) (all not read in full).

**ML methodology in symbolic computation.** [del Río–England 2024](https://doi.org/10.1007/s11786-024-00591-0) (not read in full): dataset imbalance and augmentation lessons for CAD variable ordering; relevant for train/test design.

**Other.** Lean formalisation of GB theory [arXiv:2602.12772](https://arxiv.org/abs/2602.12772) (could support machine-checked correctness claims of a new strategy; not read in full). "Discovery of Exact Equations via Computing the Gröbner Basis" (Machine Learning, 2026; [Springer](https://link.springer.com/article/10.1007/s10994-026-07112-z)) uses GBs as a tool, not a target (not read in full).

---

## 2. State-of-the-art ranking, GF(p), grevlex

| Setting | Rank | Implementation (algorithm) | Evidence | Confidence |
|---|---|---|---|---|
| Zero-dim, single prime | 1 (tie) | msolve (F4, C, GPLv2) | Groebner.jl 2023 Table 4, GF(2^30+3): within ~1.5x of best on all classic families; best on Katsura-13 (268 s) and Henrion-8 (563 s). msolve 2021: on par with Maple FGb single-prime. | High |
| Zero-dim, single prime | 1 (tie) | Groebner.jl (F4, Julia, GPL-2.0) | Same table: best or near-best on Cyclic-9, Eco-13/14, Noon-10, Reimer-9 (2044 s vs ~4000 s for msolve/Maple). | High |
| Zero-dim, single prime | 1 (tie) | Maple FGb (F4, proprietary) | Same table: best on Katsura-11/12, Eco-15. | High |
| Zero-dim | likely top tier | Magma F4 (proprietary, threads + GPU) | Only 2004 public timings; not in recent open comparisons. msolve 2021 shows Magma far behind on the full *solving* pipeline over Q, which is not a GF(p) GB comparison. | Low |
| Zero-dim | 2nd tier | openF4 (C++, GPL-3.0) | 5–20x slower than the leaders, OOM on several systems. | High |
| Dense overdetermined (crypto MQ) | 1 | M4GB (C++, GPL-3.0) | Beats FGb, Magma, OpenF4 in time and memory on Fukuoka MQ; records. | Medium (author claims, abstract) |
| Positive-dim / structured sparse | mixed | Groebner.jl / Maple / msolve F4; Singular (Buchberger-type std/slimgb) wins some | Groebner.jl 2023: Singular fastest on bayes148 (7.5 s vs 54–80 s) and jason210 (2.4 s vs 6.8–11.7 s); F4 codes fastest on mayr42, yang1, gametwo2. | Medium |
| Signature-based, open | best available | AlgebraicSolving.jl `sig_groebner_basis` (Julia), MathicGB | Actively developed (ISSAC 2026 MDD paper); no head-to-head vs msolve F4 found. Signature methods are known to win when many reductions to zero occur (regular sequences, incremental structure), but no recent public table was found. | Low |

Notes. (1) Single-prime F4 time is the right metric for scope GF(p); multi-modular tracing (msolve, Groebner.jl) matters only over Q. (2) The dimension of several benchmark systems (Cyclic-n for composite n, mayr42) should be checked when labelling zero- vs positive-dimensional; I did not confirm it from a source in this session. (3) No paper found compares signature F4 hybrids against msolve on the same hardware: a gap that a track-A paper could fill as a side result.

---

## 3. Seed shortlist

### Track A (evolve a strategy inside a known framework)

**A1. F4 in Groebner.jl (or a lean Python/C port of its structure).** Why: near state of the art, GPL-2.0, Julia is readable for an LLM, tracing gives a deterministic "learn" phase that exposes every matrix, and Bunch et al. already use it as a reward oracle. Natural evolve blocks, all correctness-preserving:
- Pair selection per round: which subset of the minimal-degree (or minimal-sugar) pairs enters the matrix, and a cap like msolve's `max_nr_pairs`. Today: normal strategy, all pairs of minimal degree.
- Reducer choice in symbolic preprocessing: when several basis elements divide a monomial, which one (sparsest, newest, smallest lead, lowest sugar). Strong effect on fill-in.
- Matrix ordering and pivot rule: column order within the 4-block structure and row order of the non-pivot block ("sparsest first" today).
- Basis update schedule: when to interreduce or drop redundant elements; ordering of Gebauer–Möller tests.
- Probabilistic vs exact elimination switch, block size.
Fitness: wall-clock on fixed hardware plus a deterministic proxy (total matrix nnz, number of zero rows, or Bunch's cols·pairs·ln deg) to reduce noise.

**A2. Signature-based GB with F4-style or single reduction (AlgebraicSolving.jl `sig_groebner_basis`, or a fresh GVW/SB implementation following Eder–Roune and the Eder–Faugère survey).** Why: the survey's three orderings and the Sun–Wang generalised criterion give a theory-backed space where any choice in a defined class remains correct. Evolve blocks:
- Module/signature order (POT, DPOT, Schreyer-type weights): must be a compatible module order; evolve within a parametrised family to keep correctness.
- Rewrite rule (which element is the canonical reducer per signature; Eder–Roune max/min ratio and beyond).
- Pair-processing order among pairs of equal signature degree; batch size for F4-style matrix building.
- Reduction depth (top-only vs full vs Sakata's selective-full).
- Basis element pruning / interreduction timing (F5C-style).
Payoff: positive-dimensional and incremental problems where zero reductions dominate.

**A3 (sanity/benchmark bridge). Buchberger with Gebauer–Möller in the Peifer environment.** Why: allows direct comparison with Peifer 2020, Shafiq 2026 (entropy, feature RL) on their exact distributions with "polynomial additions" as metric; cheap evaluation for early iterations of the evolution pipeline. Evolve block: the pair-selection key function (and tie-breaks). Weak alone for publication because two 2026 papers already occupy this niche, but useful as a calibration and to show that evolved heuristics transfer to F4.

### Track C (new algorithm family): diverse seeds of a few hundred lines

1. **Buchberger + Gebauer–Möller + sugar** (~200 lines): baseline completion; easiest to mutate structurally (e.g. lazy reduction, multi-pair reduction).
2. **Lazard / Macaulay-matrix degree-by-degree (XL-style) elimination** (~250 lines with a dense GF(p) eliminator): pure linear algebra; evolution can choose which multiples to include per degree (a space between XL and F4).
3. **GVW / G2V signature algorithm** (~200–300 lines): minimal signature method with a short proof; evolution can explore new syzygy-detection rules (must be checked by the final Buchberger test).
4. **Janet involutive completion (Gerdt–Blinkov)** (~300 lines): a different completion paradigm (prolongations by non-multiplicative variables); little recent engineering, so there is room.
5. **M4GB-style tail-reduced multiple cache** (~300 lines for a simple version): a memory/time trade-off design between Buchberger and F4; evolution can decide what to cache and when to evict.
Optional sixth: **border basis algorithm (BBA)** for zero-dim only, mainly to compare against the Kera et al. Transformer oracle.

For all track-C candidates, enforce correctness by a final verification (Buchberger S-pair criterion on the output, plus comparison of the reduced GB with msolve/Groebner.jl output over the same prime). Evolved code that fails verification gets zero fitness.

---

## 4. Novelty risk

Closest prior work, in decreasing order of risk:

1. **Agentic Computational Algebra (Anderson et al., Nov 2026, arXiv:2611.16073).** LLM agents plus an AlphaEvolve-like "AutoHelix" loop that improves msolve-based solvers. A reviewer will see this as the nearest neighbour. Difference to claim: they act on reformulation and pipeline (elimination tricks, lifting, CRT) per problem family, not on GB algorithm internals; they report family-specific compiled solvers with hours of compile time. A new contribution should evolve *general-purpose* GB strategies (pair selection, reducer choice, signature orderings) that transfer across benchmark families and are evaluated against msolve/Groebner.jl on standard benchmarks.
2. **Learned S-pair selection in Buchberger** (Peifer 2020; Mojsilović 2023; Shafiq et al. 2026 ×2). Occupies "learn the selection heuristic" in plain Buchberger, mostly on random binomial or random sparse systems, measuring polynomial additions or wall-clock in Python. A new contribution must (a) work inside F4 or signature algorithms, (b) report wall-clock against optimised C/Julia implementations on standard families, and (c) produce interpretable code rather than a neural policy. Must still beat their baselines (Sugar, Normal, Degree, Entropy, PPO) on their own distributions to pre-empt reviewers.
3. **Learned oracle inside border bases** (Kera et al. 2025). Learned pruning with guaranteed correctness for zero-dim ideals over small primes; distinguish by framework (F4/signature), primes up to 2^31, positive dimension, and no neural inference at runtime.
4. **Learned monomial order with F4 reward** (Bunch et al. 2026). Uses Groebner.jl F4 cost as reward but changes the order; fixed-grevlex work is disjoint, but reuse their proxy carefully and cite it.
5. **End-to-end Transformer GB** (Kera 2024, HATSolver, CALT). Different aim (prediction without guarantees); low overlap.
6. **Generic LLM-evolution** (FunSearch, AlphaEvolve and open clones). No GB application found in the papers retrieved; the 67-problem AlphaEvolve math paper and the Nov 2026 ML-in-CA survey do not list GB strategy evolution.

What a publishable contribution needs to show: a new strategy that is correct by construction, readable (a few lines a human can analyse and re-implement in msolve), wins on held-out benchmark families and larger instances than trained on, measured as single-prime wall-clock with a deterministic secondary metric, and ideally an explanation of why it works (e.g. reduction in fill-in or in zero rows). For ISSAC 2027, note the AI policy in the CFP: significant AI contributions must be declared, an author may co-author at most two such submissions, borderline AI-heavy papers may be rejected without external review and without rebuttal, and algorithmic submissions should consider whether "non-proprietary, energy-efficient, or small-scale tools suffice".

---

## 5. Dataset

### Sources
- **msolve examples** ([msolve.lip6.fr/examples](https://msolve.lip6.fr/examples/index.html)): Katsura 6–15, Eco 10–15, Noon 3–9 (each in a "-31" and "-qq" variant), Henrion 5–9, 17 critical-point systems cp_d_{3,4}_n_{4..10}_p_*, 56 MinRank systems, and misc (KLYZ, f633, gametwo7, phuoc1, sot1, vor1). Ready-made .ms format.
- **Groebner.jl benchmark suite** (described in arXiv:2304.06935): Chandra-n, Cyclic-n, Eco-n, Henrion-n, Katsura-n, Noon-n, Reimer-n, Hexapod, IPP; SIAN models (Cholera, Goodwin, HIV2, NF-κB, SEIRP); StructuralIdentifiability models; BioModels (BIOMD103, BIOMD123); SymbolicData-derived bayes148, gametwo2, jason210, mayr42, yang1, alea6. Includes published timings for msolve/Maple/OpenF4/Singular as reference.
- **SymbolicData** ([symbolicdata.github.io/PolynomialSystems](https://symbolicdata.github.io/PolynomialSystems)): XML resources in IntPS and ModPS directories; SDEval benchmarking tools ([arXiv:1310.5551](https://arxiv.org/abs/1310.5551)).
- **PHCpack benchmark collection** (94 systems used by Shafiq et al. 2026); location not opened in this session.
- **Random families**: Peifer n-d-s uniform/weighted binomial ideals (code in deepgroebner); Shafiq v-d-p-σ sparse random systems; random dense quadratic systems (n equations in n variables: zero-dim, regular; n−1 or n−2 equations: positive-dim); MinRank and critical-point generators as in msolve.

### Suggested sizes (GF(p) with p = 2^31−1 or 2^30+3, grevlex)
Calibrate each instance so the msolve/Groebner.jl baseline takes 0.05–5 s for training and 5–600 s for testing.
- Katsura-n: train 6–10, test 11–13.
- Cyclic-n: train 5–7, test 8–9 (check dimension; homogenised Cyclic-n gives positive-dimensional instances).
- Eco-n: train 8–11, test 12–14.
- Noon-n: train 4–7, test 8–9.
- Reimer-n: train 4–6, test 7–8.
- Henrion-n: train 5–6, test 7–8.
- Critical points cp_d_3_n_4..6 (train), cp_d_3_n_7..8 and cp_d_4_n_6..7 (test).
- MinRank small (train) / larger (test).
- Positive-dimensional: random underdetermined quadratic and cubic systems (n vars, n−1/n−2 eqs), homogenised families, mayr42, SIAN/StructuralIdentifiability models (test only).
- Random: Peifer 3-20-10 weighted and Shafiq's five distributions (both train and in-distribution test), mainly for comparison with prior ML work.

### Split
- **Size split (primary):** train on small instances of a family, test on the next 2–3 sizes. This measures generalisation in the direction that matters.
- **Family split (secondary):** hold out entire families (e.g. Reimer, Henrion, all biology models, MinRank) from training; report them separately to show transfer.
- **Prime split:** train with one prime, test with others (strategy should be prime-independent apart from accidental cancellations).
- **Distribution split for random ideals:** follow Peifer/Shafiq for in-distribution comparison; add out-of-distribution parameter shifts.
- Freeze the test set before evolution starts; use a separate validation set for selection among evolved candidates to avoid overfitting the evolutionary loop to test data.

### Metrics to report (what the literature uses)
- Wall-clock (msolve, Groebner.jl, Shafiq 2026; single-thread, fixed CPU), with the baseline implementation and version.
- Peak memory (M4GB, Groebner.jl OOM markers).
- Polynomial additions (Peifer, Mojsilović, Shafiq).
- Reductions to zero / zero rows in F4 matrices (F5 and signature literature).
- Matrix sizes per F4 round: rows, columns, nnz, and a summed cost proxy (Bunch et al.: Σ cols·pairs·ln deg).
- Maximum degree reached (solving degree) and number of rounds.
- Timeouts at a fixed budget and number of instances solved.

---

## 6. Venues

- **ISSAC 2027** ([site](https://www.issac-conference.org/2027/), [CFP](https://www.issac-conference.org/2027/calls/ISSAC27-CFP-1.txt)): Tsukuba, Japan, 12–15 July 2027. Abstract 16 January 2027; full paper 23 January 2027; first notification 10 April; rebuttal ends 17 April; final notification 24 April; camera-ready 1 May. 8 pages ACM two-column plus up to 2 pages for references and experimental results/data/code; no extended abstracts. Topics include "algorithm implementation and performance tuning". AI policy as summarised in Section 4. Software presentations and posters have later deadlines (guidelines "to be announced"; ISSAC 2026 had them in May).
- **JSC** ([Elsevier page](https://shop.elsevier.com/journals/journal-of-symbolic-computation/0747-7171)): scope covers algorithmic treatment of algebraic objects and design and implementation of symbolic computation systems; publishes Applications Letters and System Descriptions. Typical route: ISSAC paper, then extended version in the JSC ISSAC special issue (one exists for ISSAC 2025).
- **Precedent for this kind of contribution:** ISSAC accepts heuristic/strategy papers with strong experiments (sugar strategy 1991, M4GB 2017, Eder–Roune 2013, GBLA 2016, msolve 2021, MDD data structure 2026). ML-for-GB work has so far appeared at ML venues (ICML, NeurIPS, ICLR), at SCSS/ICMS, or only on arXiv; none of the ML papers above appeared at ISSAC. An evolved strategy that is correct, explained and implemented in msolve or Groebner.jl fits ISSAC; a pipeline-only paper fits an ML venue better.

---

Coverage: arXiv abstracts came from the arXiv API, and most other papers were checked only at the record level (title, authors, DOI) and marked "(not read in full)"; the papers without the mark were read through an automatic summary of their full text rather than the text itself, so check any number before reusing it. GitHub's API was blocked in this session, so licences come from repository web pages where noted and are otherwise marked unverified. The PHCpack collection page and a primary source for the normal strategy were not opened.
