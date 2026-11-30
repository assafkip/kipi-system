#!/usr/bin/env bash
# The shell door to the login failover (ASK-6053, RULE-2026-11-30-S).
#
#   claude-failover.sh --caller NAME -- claude -p ...
#
# why a shim: the shell sites build `claude` inside quoted `bash -c` strings
# (linear-worker.sh, pr-review-agent.sh). Swapping one token there is a safe edit;
# a retry written in bash would be a second failover to keep in step with
# claude_failover.py. This execs that module, so there is one.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$HERE/claude_failover.py" "$@"
