#!/usr/bin/env bash
# Run the second part of test-review-reopen-refusal.sh, which tests
# pr-review-agent.sh, review-rounds.py, fleet-run.sh, pr-verdict-lib.sh,
# repo-slug-lib.sh, env-failure-lib.sh, reviewer-token-lib.sh and review-lean-lib.sh.
exec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/test-review-reopen-refusal.sh" second
