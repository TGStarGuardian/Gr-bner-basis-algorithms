#!/usr/bin/env bash
# Stage 2: compare against a double-precision reference on random inputs of several sizes.
set -euo pipefail
./bench check "$EVOLVER_RESULT"
