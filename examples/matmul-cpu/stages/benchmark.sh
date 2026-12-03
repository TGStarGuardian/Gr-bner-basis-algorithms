#!/usr/bin/env bash
# Stage 3: 2 warm-ups + 5 timed runs for n = 256 and n = 1024.
# Reports latency_ms (n=1024, with samples) and latency_small_ms (n=256 median).
set -euo pipefail
./bench time "$EVOLVER_RESULT"
