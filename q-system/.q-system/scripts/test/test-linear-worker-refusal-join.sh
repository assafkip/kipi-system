#!/usr/bin/env bash
# Runs part join of test-linear-worker-refusal.sh, which tests linear-worker.sh,
# linear-sync.py, review-rounds.py and attempts-ledger.py.
exec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/test-linear-worker-refusal.sh" join
