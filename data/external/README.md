Henrion 5–7 from the msolve example collection
(https://gitlab.lip6.fr/eder/msolve-examples, `zero-dimensional/henrionN.ms`), with rational
coefficients mapped to GF(2^31−1). `build_dataset.py` rewrites the characteristic for other primes;
coefficients are already reduced mod 2^31−1, so instances for other primes are a different (but
fixed and reproducible) system with the same support. SIAN models (Cholera, Goodwin, HIV2, NF-κB,
SEIRP; https://github.com/alexeyovchinnikov/SIAN-Julia) are reserved for the msolve-level benchmark
because this engine cannot finish them.
