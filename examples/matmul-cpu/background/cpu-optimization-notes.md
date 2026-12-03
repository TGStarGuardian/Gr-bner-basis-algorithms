# CPU matrix-multiply optimization notes

- The naive i-j-k loop strides through `b` column-wise (stride n floats), which misses cache on
  almost every access for large n. Reordering to i-k-j makes the inner loop stream contiguous rows
  of `b` and `c`, and lets the compiler vectorize it.
- Cache blocking (tiling) over i, k and j keeps working sets in L1/L2. Typical tiles: 32–128.
- The build uses `-O3 -march=native -fopenmp`; AVX2 and FMA are available, `<immintrin.h>` and
  `<omp.h>` are included by `matmul.h`. `#pragma omp parallel for` over rows of `c` scales across
  cores; avoid parallelizing loops where threads write the same elements.
- `c` is NOT zeroed by the caller: initialize it before accumulating.
- Sizes are arbitrary (correctness uses n = 1, 3, 16, 33, 64, 100, 256, 257): handle remainders.
- Pointer aliasing: `restrict` qualifiers on local copies can help the vectorizer.
