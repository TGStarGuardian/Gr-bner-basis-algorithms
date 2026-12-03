#!/usr/bin/env bash
# Stage 1: compile the Program with the harness. Compiler errors go to stderr and become Feedback.
set -euo pipefail
gcc -O3 -march=native -fopenmp -std=c11 -Wall -o bench harness/bench.c "$EVOLVER_PROGRAM" -lm
echo '{"passed": true}' > "$EVOLVER_RESULT"
