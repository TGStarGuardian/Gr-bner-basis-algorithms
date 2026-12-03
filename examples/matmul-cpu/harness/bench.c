// Test and benchmark harness for the matmul-cpu Problem. Not evolved.
//   bench check <result.json>   correctness against a double-precision reference
//   bench time  <result.json>   2 warm-ups + 5 timed runs for n = 256 and n = 1024
#define _POSIX_C_SOURCE 199309L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <time.h>
#include "../src/matmul.h"

static unsigned long long rng = 88172645463325252ULL;
static float frand(void) {
    rng ^= rng << 13; rng ^= rng >> 7; rng ^= rng << 17;
    return (float)((rng >> 11) * (1.0 / 9007199254740992.0)) * 2.0f - 1.0f;
}
static float *alloc(int n) {
    float *p = aligned_alloc(64, ((size_t)n * n * sizeof(float) + 63) / 64 * 64);
    for (long i = 0; i < (long)n * n; i++) p[i] = frand();
    return p;
}
static double now(void) {
    struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec * 1e-9;
}
static int cmp(const void *x, const void *y) {
    double a = *(const double *)x, b = *(const double *)y; return (a > b) - (a < b);
}

static int check(FILE *out) {
    int sizes[] = {1, 3, 16, 33, 64, 100, 256, 257};
    for (unsigned s = 0; s < sizeof sizes / sizeof *sizes; s++) {
        int n = sizes[s];
        float *a = alloc(n), *b = alloc(n), *c = alloc(n);   /* c starts with garbage */
        matmul(a, b, c, n);
        double maxrel = 0;
        for (int i = 0; i < n; i++)
            for (int j = 0; j < n; j++) {
                double ref = 0, mag = 0;
                for (int k = 0; k < n; k++) { ref += (double)a[i*n+k] * b[k*n+j]; mag += fabs((double)a[i*n+k] * b[k*n+j]); }
                double err = fabs(c[i*n+j] - ref) / (mag > 1e-30 ? mag : 1.0);
                if (!(err <= 1e-4)) {   /* also catches NaN */
                    fprintf(out, "{\"passed\": false, \"feedback\": \"wrong result for n=%d at (%d,%d): got %g, expected %g (relative error %.3g > 1e-4)\"}",
                            n, i, j, c[i*n+j], ref, err);
                    return 0;
                }
                if (err > maxrel) maxrel = err;
            }
        free(a); free(b); free(c);
    }
    fprintf(out, "{\"passed\": true, \"feedback\": \"all sizes correct\"}");
    return 0;
}

static void time_n(int n, int warm, int reps, double *samples) {
    float *a = alloc(n), *b = alloc(n), *c = alloc(n);
    for (int w = 0; w < warm; w++) matmul(a, b, c, n);
    for (int r = 0; r < reps; r++) {
        double t = now();
        matmul(a, b, c, n);
        samples[r] = (now() - t) * 1e3;
    }
    free(a); free(b); free(c);
}

static int timing(FILE *out) {
    double big[5], small[5], sorted[5];
    time_n(256, 2, 5, small);
    time_n(1024, 2, 5, big);
    memcpy(sorted, small, sizeof sorted);
    qsort(sorted, 5, sizeof(double), cmp);
    double gflops = 2.0 * 1024 * 1024 * 1024;
    memcpy(sorted, big, sizeof sorted);
    qsort(sorted, 5, sizeof(double), cmp);
    double med_big = sorted[2];
    memcpy(sorted, small, sizeof sorted);
    qsort(sorted, 5, sizeof(double), cmp);
    fprintf(out, "{\"passed\": true, \"scores\": {\"latency_ms\": {\"samples\": [%.4f, %.4f, %.4f, %.4f, %.4f]}, "
                 "\"latency_small_ms\": %.4f}, \"feedback\": \"n=1024: median %.2f ms (%.1f GFLOP/s); n=256: median %.3f ms\"}",
            big[0], big[1], big[2], big[3], big[4], sorted[2], med_big, gflops / (med_big * 1e6), sorted[2]);
    return 0;
}

int main(int argc, char **argv) {
    if (argc != 3) { fprintf(stderr, "usage: bench check|time result.json\n"); return 2; }
    FILE *out = fopen(argv[2], "w");
    if (!out) { perror("result"); return 2; }
    int rc = strcmp(argv[1], "check") == 0 ? check(out) : timing(out);
    fclose(out);
    return rc;
}
