#!/bin/bash
set -euo pipefail
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-2}"
export MKL_NUM_THREADS="${MKL_NUM_THREADS:-2}"
export MALLOC_ARENA_MAX="${MALLOC_ARENA_MAX:-2}"
exec "$HOME/miniconda3/envs/sam3/bin/python" -u "$HOME/Jarvis/bin/sam3_queue.py"
