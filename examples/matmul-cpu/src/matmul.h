#ifndef MATMUL_H
#define MATMUL_H
#include <stdlib.h>
#include <string.h>
#include <math.h>
#ifdef _OPENMP
#include <omp.h>
#endif
#ifdef __AVX2__
#include <immintrin.h>
#endif

/* c = a * b for n x n row-major float32 matrices. c is not zeroed by the caller. */
void matmul(const float *a, const float *b, float *c, int n);
#endif
