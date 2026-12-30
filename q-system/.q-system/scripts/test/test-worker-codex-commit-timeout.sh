#!/usr/bin/env bash
# The worker commits for Codex, saves a timed-out tree, and bills a hand run to
# the plan (ASK-5847).
#
# WHY THIS EXISTS. Measured 2026-11-27:
#   - Codex's workspace-write sandbox keeps .git read-only ("sandbox denied
#     creation of Git's index.lock"), so a Codex run could never commit and
#     parked its ticket blocked:capability for 14 days.
#   - 14 of about 20 worker runs died at the 1800s wall clock; each kill threw
#     the tree away and the retry restarted from scratch.
#   - a manual `linear-worker.sh --issue` run billed the API key unless someone
#     remembered KIPI_FLEET_API_KEYS=0.
#
# The functions are lifted out of linear-worker.sh by name, so the cases follow
# the shipped code. Everything runs in a temp git repo; no network, no runner.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$ROOT/q-system/.q-system/scripts/linear-worker.sh}"
DISPATCH="$ROOT/kipi-dispatch.sh"
PASS=0; FAIL=0
ok()  { PASS=$((PASS + 1)); echo "  ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL $1"; [ -n "${2:-}" ] && printf '       %s\n' "$2"; }
[ -f "$WORKER" ] || { echo "FATAL: linear-worker.sh not found at $WORKER"; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
lift() {  # lift <function-name>: print that function's definition from the worker
  awk -v n="$1" '$0 ~ "^"n"\\(\\) \\{" {on=1} on {print} on && /^}/ {exit}' "$WORKER"
}
LIB="$WORK/lib.sh"
{
  echo 'TS() { date -u +%Y-%m-%dT%H:%M:%SZ; }'
  echo 'say() { echo "$(TS) $*" | tee -a "$LOG"; }'
  # The one sentinel list is a block since ASK-7806 (the cleared list feeds the
  # excludes); a one-line grep lifted an empty array and 9 cases went red.
  sed -n '/^RUNNER_DISPATCH_CLEARED=/,/^unset _s$/p' "$WORKER" | grep -q '^unset _s$' \
    || { echo "FATAL: could not lift the sentinel list block from $WORKER" >&2; exit 1; }
  sed -n '/^RUNNER_DISPATCH_CLEARED=/,/^unset _s$/p' "$WORKER"
  for f in manual_issue_run_bills_plan run_bounded reap_group stage_runner_edits commit_runner_edits conflict_open conflict_fresh tree_fingerprint second_seat_run edits_in_last_10m codex_runner_note; do
    body="$(lift "$f")"
    [ -n "$body" ] || { echo "FATAL: could not lift $f() from $WORKER" >&2; exit 1; }
    printf '%s\n' "$body"
  done
} > "$LIB"
LOG="$WORK/worker.log"; : > "$LOG"
export LOG
# shellcheck disable=SC1090
. "$LIB"

# 1. A hand --issue run bills the plan; a dispatched run, a set switch, or a
#    non --issue run are left alone.
( unset KIPI_FLEET_API_KEYS KIPI_WORKER_INVOKER; manual_issue_run_bills_plan --apply --issue ASK-1 ) \
  && ok "hand --issue run with no switch set bills the plan" \
  || bad "hand --issue run did not default to the plan"
( unset KIPI_FLEET_API_KEYS; KIPI_WORKER_INVOKER=dispatcher manual_issue_run_bills_plan --apply --issue ASK-1 ) \
  && bad "a dispatched run was forced onto the plan; the dispatcher decides its billing" \
  || ok "a dispatched run keeps the dispatcher's billing decision"
( unset KIPI_WORKER_INVOKER; KIPI_FLEET_API_KEYS=1 manual_issue_run_bills_plan --issue ASK-1 ) \
  && bad "an explicit KIPI_FLEET_API_KEYS=1 was overridden" \
  || ok "an explicit KIPI_FLEET_API_KEYS is honoured"
( unset KIPI_FLEET_API_KEYS KIPI_WORKER_INVOKER; manual_issue_run_bills_plan --apply --limit 1 ) \
  && bad "a run without --issue was forced onto the plan" \
  || ok "a run without --issue is not a hand run"
grep -q '^if manual_issue_run_bills_plan "\$@"; then export KIPI_FLEET_API_KEYS=0; fi$' "$WORKER" \
  && ok "the worker calls it on its own argv before fleet_keyed is read" \
  || bad "the worker never calls manual_issue_run_bills_plan on its argv"
grep -q '^export KIPI_WORKER_INVOKER=dispatcher$' "$DISPATCH" \
  && ok "kipi-dispatch.sh marks its runs" \
  || bad "kipi-dispatch.sh does not export KIPI_WORKER_INVOKER=dispatcher"

# 2. KIPI_WORKER_TIMEOUT overrides the 1800s default; junk falls back.
TBLOCK="$(awk '/^TIMEOUT_SECONDS=1800$/ {on=1} on {print} on && /^esac$/ {exit}' "$WORKER")"
[ -n "$TBLOCK" ] || bad "could not lift the TIMEOUT_SECONDS block"
t_for() { ( if [ -n "$1" ]; then export KIPI_WORKER_TIMEOUT="$1"; else unset KIPI_WORKER_TIMEOUT; fi
            eval "$TBLOCK" 2>/dev/null; echo "$TIMEOUT_SECONDS" ); }
[ "$(t_for '')" = "1800" ] && ok "default wall clock stays 1800s" || bad "default is $(t_for '')"
[ "$(t_for 5400)" = "5400" ] && ok "KIPI_WORKER_TIMEOUT=5400 is read" || bad "override read as $(t_for 5400)"
[ "$(t_for abc)" = "1800" ] && ok "a non-number falls back to 1800" || bad "junk read as $(t_for abc)"

# A tree to work in.
G() { git -c user.email=t@t.t -c user.name=t "$@"; }
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t.t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t.t
TREE="$WORK/tree"; git init -q "$TREE"; echo base > "$TREE/a.txt"
G -C "$TREE" add -A; G -C "$TREE" commit -q -m base
BASE_SHA="$(git -C "$TREE" rev-parse HEAD)"

# 3. A clean tree makes no commit.
commit_runner_edits "$TREE" ASK-9 "nothing" && bad "a clean tree produced a commit" \
  || ok "a clean tree makes no commit"
[ "$(git -C "$TREE" rev-parse HEAD)" = "$BASE_SHA" ] || bad "HEAD moved on a clean tree"

# 3b. Sentinels and their .probe files alone are not edits to commit.
( cd "$TREE" && echo "bin:x" > .codex-blocked-capability.probe && echo why > .sana-blocked-capability.probe )
commit_runner_edits "$TREE" ASK-9 "sentinels only" && bad "sentinel files alone produced a commit" \
  || ok "a tree holding only runner sentinels makes no commit"

# 4. Codex-style run: edits only, no commit. The worker commits it.
( cd "$TREE" && echo "codex edit" > b.txt )
commit_runner_edits "$TREE" ASK-9 "Codex edits, committed by the worker" \
  && ok "the worker commits a runner's uncommitted edits" \
  || bad "the worker did not commit the runner's edits" "$(tail -3 "$LOG")"
git -C "$TREE" log -1 --pretty=%s | grep -q '(ASK-9)$' \
  && ok "the commit message carries the issue id (the commit-msg gate needs it)" \
  || bad "commit subject: $(git -C "$TREE" log -1 --pretty=%s)"
git -C "$TREE" show --name-only --pretty= HEAD | grep -qx b.txt || bad "b.txt not in the commit"
git -C "$TREE" show --name-only --pretty= HEAD | grep -q 'probe' \
  && bad "a .probe sentinel rode along in the runner commit (PR #912 round 1)" \
  || ok "the .probe sentinels stay out of the runner commit"

# 4b. A gitignored .linear-claims.json in the tree must not stop the commit
#     (ASK-7425: git add with an exclude pathspec that names an ignored file
#     exits 1, so ASK-7417's Ergo edits were left uncommitted).
( cd "$TREE" && echo ".linear-claims.json" >> .gitignore && G add .gitignore && G commit -q -m ignore \
  && echo '{}' > .linear-claims.json && echo "ergo edit" > d.txt )
commit_runner_edits "$TREE" ASK-9 "Ergo edits beside an ignored claims file" \
  && ok "an ignored .linear-claims.json does not stop the worker committing edits" \
  || bad "an ignored .linear-claims.json stopped the commit (ASK-7425)" "$(tail -3 "$LOG")"
git -C "$TREE" show --name-only --pretty= HEAD | grep -qx d.txt || bad "d.txt not in the commit"
git -C "$TREE" show --name-only --pretty= HEAD | grep -q 'linear-claims' \
  && bad "the claims file rode along in the runner commit" \
  || ok "the claims file stays out of the runner commit"

# 5. A run that hits the wall clock: RUN_TIMED_OUT=1, and the partial tree is
#    saved as a WIP commit the next attempt starts from.
run_bounded 1 bash -c "cd '$TREE' && echo partial > c.txt && sleep 10"
[ "${RUN_TIMED_OUT:-}" = "1" ] && ok "a run killed at the wall clock reads RUN_TIMED_OUT=1 (elapsed ${RUN_ELAPSED}s)" \
  || bad "a killed run read RUN_TIMED_OUT='${RUN_TIMED_OUT:-}' elapsed='${RUN_ELAPSED:-}'"
commit_runner_edits "$TREE" ASK-9 "WIP: wall clock ended this run" || bad "no WIP commit after the timeout"
NEXT="$WORK/next"; git -C "$TREE" worktree add -q "$NEXT" HEAD 2>/dev/null
[ "$(cat "$NEXT/c.txt" 2>/dev/null)" = "partial" ] \
  && ok "the next attempt starts from the WIP commit and has the partial work" \
  || bad "the WIP commit does not carry the partial tree"

# 5b. The wall clock kills the runner's descendants, not just its outer shell.
# The heartbeat is a grandchild bash loop; a kill of only the outer bash leaves
# it writing, which is exactly how an OpenCode subagent used to outlive a run.
HEARTBEAT="$WORK/heartbeat"
run_bounded 1 bash -c "bash -c 'while :; do echo tick >> \"$HEARTBEAT\"; sleep 0.2; done' & wait"
ticks_at_return="$(wc -l < "$HEARTBEAT" 2>/dev/null || echo 0)"
sleep 1
ticks_after_wait="$(wc -l < "$HEARTBEAT" 2>/dev/null || echo 0)"
[ "$ticks_at_return" = "$ticks_after_wait" ] \
  && ok "the wall-clock kill reached the child and grandchild" \
  || bad "a descendant outlived the wall clock ($ticks_at_return -> $ticks_after_wait ticks)"

run_bounded 5 true
[ "${RUN_TIMED_OUT:-}" = "0" ] && ok "a run that finishes in time reads RUN_TIMED_OUT=0" \
  || bad "a fast run read RUN_TIMED_OUT='${RUN_TIMED_OUT:-}'"

# 6. The Codex prompt carries the issue and says not to call Linear or commit.
SYNC="$WORK/stub-sync/sync.py"
mkdir -p "$WORK/stub-sync"
cat > "$SYNC" <<'PY'
import sys
print("DOR_MARKER for", sys.argv[2])
PY
SYNC_WRITE_RC=$?
[ -f "$SYNC" ] || bad "fixture: the stub $SYNC was not written (rc=$SYNC_WRITE_RC); WORK holds: $(ls -la "$WORK" 2>&1 | tr '\n' ' ')"
NOTE="$(codex_runner_note ASK-9)"
grep -q 'Do NOT call Linear' <<<"$NOTE" && ok "the Codex note says not to call Linear" || bad "no Linear line in the note"
grep -q 'Do NOT run git add or git commit' <<<"$NOTE" && ok "the Codex note says not to commit" || bad "no commit line in the note"
# Said on one line with the stub's own output and stderr: on CI run 46129612748
# this went red while green locally, and the multi-line note hid why.
grep -q 'DOR_MARKER for ASK-9' <<<"$NOTE" && ok "the note carries the issue the worker read" \
  || bad "the issue text is not in the note; stub said: $(python3 "$SYNC" comments ASK-9 --with-description 2>&1 | tr '\n' ' ') (python3=$(command -v python3), SYNC=$SYNC)"

# 7. Both hand-overs (rung 2 and the second runner) go through second_seat_run, the one
#    place that runs a second seat and commits its edits (ASK-3817). Rung 2 passes `wip`.
[ "$(grep -c '^ *second_seat_run "' "$WORKER")" = "2" ] \
  && grep -q '^ *second_seat_run ".*(cap-ladder rung 2)" wip; return' "$WORKER" \
  && ok "both second-seat launches go through second_seat_run, rung 2 with wip" \
  || bad "expected 2 second_seat_run call sites, rung 2 with wip: $(grep -n '^ *second_seat_run "' "$WORKER" | tr '\n' ' ')"
grep -q 'say "run-duration \$ISSUE secs=' "$WORKER" && ok "every run logs a run-duration line" || bad "no run-duration line"
SCRIPT_DIR="$ROOT/q-system/.q-system/scripts"
# The commit rule itself, with the run stubbed: $1 = edit the tree?, $2 = timed out?, $3 = wip
seat_commits() {
  ( TREE="$WORK/seat-$1$2${3:-}"; mkdir -p "$TREE"; git init -q "$TREE"; G -C "$TREE" commit -q --allow-empty -m s
    ISSUE=ASK-9; LOG=/dev/null; RUN_OUT_FILE="$WORK/seat.out"; TIMEOUT_SECONDS=1; STATE_DIR="$WORK"; N=0
    SECOND_RUNNER_CHAIN="codex:primary "; CODEX_CMD=true; say() { :; }; codex_env_reason() { return 1; }
    run_bounded() { RUN_TIMED_OUT="$TO"; [ "$ED" = 1 ] && echo edit > "$TREE/e.txt"; return 0; }
    commit_runner_edits() { N=$((N + 1)); }
    ED="$1"; TO="$2"; second_seat_run p "(label)" "${3:-}"; printf '%s' "$N" )
}
[ "$(seat_commits 1 0 wip)" = "1" ] && [ "$(seat_commits 1 1 wip)" = "0" ] && [ "$(seat_commits 1 1)" = "1" ] \
  && ok "a second-seat run commits unless rung 2 timed out (then the WIP commit owns the tree)" \
  || bad "second-seat commit rule: edited=$(seat_commits 1 0 wip) timed-out-wip=$(seat_commits 1 1 wip) timed-out=$(seat_commits 1 1), want 1 0 1"
[ "$(seat_commits 0 0)" = "0" ] && ok "no second-seat commit on a tree the runner did not change" \
  || bad "a second-seat commit is not gated on the fingerprint"

# 7b. A dead Codex login is remembered by the worker's own run, in the one store that every
#     caller reads (ASK-3829). The login's own model is refused: the reviewer names another one.
export KIPI_CODEX_BIN="$WORK/codex.sh"
seat_env() { env HOME="$WORK/home" KIPI_STATE_DIR="$WORK/seats" "$@"; }
LOGIN="$(seat_env python3 "$SCRIPT_DIR/model_route.py" codex-home primary)"
case "$LOGIN" in "$WORK"/*) mkdir -p "$LOGIN" "$WORK/seats"; : > "$LOGIN/auth.json" ;; *) bad "the login folder is not the test's: $LOGIN" ;; esac
seat_run() {  # seat_run <error line>: one second-seat run, then the worker's own door, then the reviewer's question
  ( TREE="$FP0"; ISSUE=ASK-9; LOG=/dev/null; RUN_OUT_FILE="$WORK/seat.out"; TIMEOUT_SECONDS=20; STATE_DIR="$WORK"
    export HOME="$WORK/home" KIPI_STATE_DIR="$WORK/seats"
    SECOND_RUNNER_CHAIN="codex:primary "; say() { :; }; codex_env_reason() { return 1; }
    CODEX_CMD="bash '$SCRIPT_DIR/fleet-run.sh' codex-exec --model @LINK@ --"
    printf '%s\n' '#!/usr/bin/env bash' "[ -z \"$1\" ] || { echo \"$1\"; exit 1; }" > "$KIPI_CODEX_BIN"; chmod +x "$KIPI_CODEX_BIN"
    second_seat_run p "(label)" >/dev/null 2>&1
    bash "$SCRIPT_DIR/fleet-run.sh" codex-exec --model codex:primary -- p >/dev/null 2>&1; printf '%s ' "$?"
    python3 "$SCRIPT_DIR/model_route.py" seat look --link codex:primary --model gpt-other >/dev/null 2>&1; printf '%s' "$?" )
}
FP0="$WORK/seat-tree"; git init -q "$FP0"; G -C "$FP0" commit -q --allow-empty -m s
REFUSED="ERROR: The 'gpt-x' model is not supported when using Codex"
got="$(seat_run "ERROR: You have hit your usage limit.")"
[ "$got" = "77 77" ] && ok "a login that is out of quota is skipped by the next caller" || bad "after an outage the callers read '$got', want 77 77"
seat_env python3 "$SCRIPT_DIR/model_route.py" seat result --link codex:primary --model default --rc 0
got="$(seat_run "2026-12-28T00:00:00Z ERROR rmcp::transport::worker: AuthRequired")"
[ "$got" = "1 0" ] && ok "a crash after the Canva sign-in error closes no login" || bad "after an rmcp error: '$got', want 1 0"
got="$(seat_run "$REFUSED")"
[ "$got" = "77 0" ] && ok "a refused default model closes the login for the worker only" || bad "after a refused model: '$got', want 77 0"
seat_env python3 "$SCRIPT_DIR/model_route.py" seat result --link codex:primary --model gpt-other --rc 1 --why "$REFUSED"
got="$(seat_run "")"
[ "$got" = "77 77" ] && ok "two refused models of one login are both remembered" || bad "after two refused models: '$got', want 77 77"
seat_env python3 "$SCRIPT_DIR/model_route.py" seat result --link codex:primary --model default --rc 0
got="$(seat_run "")"
[ "$got" = "0 77" ] && ok "a run that answered opens the login again, for its own model" || bad "after an answer: '$got', want 0 77"

# 8. The fingerprint: still on an untouched tree, moves on a real edit, blind to
#    sentinels. Leftovers nobody touched must not score as a continuation.
FP="$WORK/fp"; git init -q "$FP"; echo a > "$FP/a.txt"; G -C "$FP" add -A; G -C "$FP" commit -q -m a
echo leftover >> "$FP/a.txt"
F0="$(tree_fingerprint "$FP")"
[ "$(tree_fingerprint "$FP")" = "$F0" ] && ok "an untouched dirty tree keeps its fingerprint" || bad "fingerprint is not stable"
echo probe > "$FP/.codex-blocked-capability.probe"
[ "$(tree_fingerprint "$FP")" = "$F0" ] && ok "a sentinel does not move the fingerprint" || bad "a sentinel moved the fingerprint"
echo new > "$FP/n.txt"
[ "$(tree_fingerprint "$FP")" != "$F0" ] && ok "a new file moves the fingerprint" || bad "a new file did not move the fingerprint"
F1="$(tree_fingerprint "$FP")"; echo changed > "$FP/n.txt"
[ "$(tree_fingerprint "$FP")" != "$F1" ] && ok "editing an untracked file moves the fingerprint" || bad "untracked edit not seen"

# 9. A refused commit returns 2 and leaves nothing staged.
printf '#!/bin/sh\nexit 1\n' > "$FP/.git/hooks/pre-commit"; chmod +x "$FP/.git/hooks/pre-commit"
commit_runner_edits "$FP" ASK-9 "refused"; rc=$?
[ "$rc" = "2" ] && [ -z "$(git -C "$FP" diff --cached --name-only)" ] \
  && ok "a refused commit returns 2 and unstages, edits kept" \
  || bad "refused commit: rc=$rc staged=$(git -C "$FP" diff --cached --name-only | tr '\n' ' ')"
[ -f "$FP/n.txt" ] || bad "a refused commit lost the edit"

echo "PASS: $PASS  FAIL: $FAIL"
[ "$FAIL" = 0 ]
