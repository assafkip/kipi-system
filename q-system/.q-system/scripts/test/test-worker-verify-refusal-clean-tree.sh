#!/usr/bin/env bash
# ASK-7777: a commit refused by verify must not leave the runner's edits in the
# tree. ASK-7872: they are kept on a ref of their own, never in the stash list
# that every worktree of the repo shares; stall-check counts each final refusal;
# and a run whose commit was refused never closes its ticket as already done.
#
# Through the real linear-worker.sh, the real Ergo build route and a real git
# pre-commit hook. Five cases:
#   clean:  the edits are kept on the ref, so no "edits left in" row is logged and
#     stall-check counts one final refusal, below the floor for an alert.
#   done-claim: the refused run also wrote .sana-already-done. The ticket stays
#     open and the run is charged under the check that refused it.
#   stash-fail: keeping the edits fails (the hook leaves index.lock on the second
#     refusal), so the dirty tree must still be visible to stall-check.
#   second-runner: Sana refuses on capability, the second runner's commit is
#     refused, and the final cleanup must run for that refusal too.
#   timeout: the wall clock kills the build, its WIP commit is refused, and the
#     partial tree must stay for the next attempt, not be stashed as a final
#     refusal. The log must keep telling the truth that the edits are in the tree.
# The clean, done-claim and stash-fail cases must end with the attempts ledger naming verify.
set -uo pipefail
unset KIPI_ROUTE_SEAT TARGET_REPO KIPI_TARGET_REPO
export KIPI_FLEET_API_KEYS=0

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_SCRIPTS="$(cd "$SCRIPT_DIR/.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$REPO_SCRIPTS/linear-worker.sh}"

PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL %s\n     %s\n' "$1" "${2:-}"; }

WORK="$(mktemp -d)"
# The free disk of this Mac decides nothing here (ASK-7562): the worker reads a floor of 0.
printf '{"refuse_worktree_below_gb": 0}' > "$WORK/reaper.json"
export KIPI_WORKTREE_REAPER_CONFIG="$WORK/reaper.json"
trap 'kill "${SRV_PID:-}" 2>/dev/null; [ -n "${KEEP:-}" ] && echo "kept: $WORK" || rm -rf "$WORK"' EXIT

cat > "$WORK/fixture-server.py" <<'PY'
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

def issue(ident):
    return {"id": ident, "identifier": ident, "title": "fixture " + ident,
            "description": "## Definition of Ready\nOutcome: x",
            "state": {"name": "backlog", "type": "backlog"},
            "project": {"name": "kipi-system"},
            "labels": {"nodes": [{"name": "owner:sana"}]}}

BOARD = [issue("ASK-811")]

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        # The Done move is answered with success and written down, so a wrong
        # close is seen here and not hidden behind a failed write.
        if "issueUpdate" in body:
            with open(sys.argv[1], "a") as fh:
                fh.write(body + "\n")
            data = {"issueUpdate": {"success": True, "issue": {"id": "ASK-811", "identifier": "ASK-811"}}}
        elif "commentCreate" in body:
            data = {"commentCreate": {"success": True, "comment": {"id": "c1"}}}
        elif "states(" in body:
            data = {"team": {"states": {"nodes": [
                {"id": "state-done", "name": "Done", "type": "completed", "position": 1}]}}}
        elif "issue(id:" in body:
            data = {"issue": dict(BOARD[0], team={"id": "t"})}
        elif "teams(" in body:
            data = {"teams": {"nodes": [{"id": "t"}]}}
        else:
            data = {"issues": {"nodes": BOARD,
                               "pageInfo": {"hasNextPage": False, "endCursor": None}}}
        out = json.dumps({"data": data}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out))); self.end_headers()
        self.wfile.write(out)

srv = HTTPServer(("127.0.0.1", 0), H)
print(srv.server_port, flush=True)
srv.serve_forever()
PY
MOVES="$WORK/moves"; : > "$MOVES"
python3 "$WORK/fixture-server.py" "$MOVES" > "$WORK/port" 2> "$WORK/server.err" &
SRV_PID=$!
for _ in $(seq 1 100); do PORT="$(cat "$WORK/port" 2>/dev/null)"; [ -n "${PORT:-}" ] && break; sleep 0.1; done
[ -n "${PORT:-}" ] || { echo "fixture server did not start"; exit 1; }

STUB="$WORK/stub"; mkdir -p "$STUB"
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUB/gh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$WORK/fake-reviewer.sh"
cat > "$WORK/fake-codex.sh" <<'SH'
#!/usr/bin/env bash
echo call >> "${KIPI_TEST_CASE_DIR:?}/codex.calls"
if [ "${KIPI_TEST_SECOND_RUNNER:-0}" = "1" ]; then
  echo "bad build" > codex-output.txt
fi
exit 0
SH
printf '#!/usr/bin/env bash\nexit 0\n' > "$WORK/notify.sh"
cat > "$STUB/claude" <<'SH'
#!/usr/bin/env bash
echo "claude $*" >> "${KIPI_TEST_CASE_DIR:?}/claude.calls"
exit 0
SH
cat > "$STUB/opencode" <<'SH'
#!/usr/bin/env bash
printf '%s\n' "$@" > "${KIPI_TEST_CASE_DIR:?}/opencode.argv"
echo call >> "${KIPI_TEST_CASE_DIR:?}/opencode.calls"
dir=""; prev=""
for a in "$@"; do [ "$prev" = "--dir" ] && dir="$a"; prev="$a"; done
if [ "${KIPI_TEST_TIMEOUT:-0}" = "1" ]; then
  [ -z "$dir" ] || printf '%s' 'the fixture runner lacks the fixture capability' > "$dir/.sana-blocked-capability"
  [ -z "$dir" ] || echo "bad build" > "$dir/ergo-output.txt"
  : > "$KIPI_TEST_CASE_DIR/build.started"
  sleep 30
elif [ "${KIPI_TEST_SECOND_RUNNER:-0}" = "1" ]; then
  [ -z "$dir" ] || printf '%s' 'the fixture runner lacks the fixture capability' > "$dir/.sana-blocked-capability"
else
  [ -z "$dir" ] || echo "bad build" > "$dir/ergo-output.txt"
  if [ "${KIPI_TEST_DONE_CLAIM:-0}" = "1" ] && [ -n "$dir" ]; then
    printf '%s' 'recon: the outcome already holds on main' > "$dir/.sana-already-done"
  fi
fi
echo "done"
exit 0
SH
# The worker's wall clock is `sleep <KIPI_WORKER_TIMEOUT>`. In the timeout case it starts
# once the build has written its files. One second from the worker's own start ended before
# a build on a loaded Mac had begun: red 3 of 3 there on 2026-12-23.
cat > "$STUB/sleep" <<'SH'
#!/usr/bin/env bash
if [ "${KIPI_TEST_TIMEOUT:-0}" = "1" ] && [ "${1:-}" = "${KIPI_WORKER_TIMEOUT:-none}" ]; then
  n=0
  while [ ! -e "${KIPI_TEST_CASE_DIR:?}/build.started" ] && [ "$n" -lt 1200 ]; do /bin/sleep 0.1; n=$((n+1)); done
fi
exec /bin/sleep "$@"
SH
chmod +x "$STUB"/* "$WORK"/*.sh

cat > "$WORK/refusing-hook" <<'SH'
#!/usr/bin/env bash
if git diff --cached | grep -q 'bad build'; then
  echo "verify.sh FAILED (1/5): pytest:q-consult (258 selected)"
  echo "🥊 verify: verify.sh failed on the STAGED snapshot. Same script runs at pre-push and CI, so this will not pass later. (8.31 seconds)"
  if [ "${KIPI_TEST_STASH_FAIL:-0}" = "1" ]; then
    n=0
    [ ! -f "${KIPI_TEST_HOOK_COUNT:?}" ] || n="$(cat "$KIPI_TEST_HOOK_COUNT")"
    n=$((n+1)); echo "$n" > "$KIPI_TEST_HOOK_COUNT"
    if [ "$n" -ge 2 ]; then
      : > "$(git rev-parse --git-path index.lock)"
    fi
  fi
  exit 1
fi
exit 0
SH

stall_counts() {
  STALL="$REPO_SCRIPTS/stall-check.py" LOG="$1" python3 - <<'PY'
import datetime, importlib.util, os, pathlib
spec = importlib.util.spec_from_file_location("stall_check", os.environ["STALL"])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
out = m.read_worker_outcomes(pathlib.Path(os.environ["LOG"]),
                            datetime.datetime.now(datetime.timezone.utc))
failure = m.consumer_failure(out)
print(out["refusals"], out["checks"].get("verify", 0),
      out.get("refused", {}).get("verify", 0),
      "none" if failure is None else failure["reason"])
PY
}

run_case() {
  local name="$1" stash_fail="$2" second_runner="${3:-0}" timeout="${4:-0}" done_claim="${5:-0}" base rc
  base="$WORK/$name"; mkdir -p "$base"
  git init --quiet --bare "$base/origin.git"
  git -C "$base/origin.git" symbolic-ref HEAD refs/heads/main
  git init --quiet "$base/kipi-system"
  git -C "$base/kipi-system" config user.email t@t
  git -C "$base/kipi-system" config user.name t
  printf '.linear-claims.json\n.sana-*\n.codex-*\n' > "$base/kipi-system/.gitignore"
  : > "$base/kipi-system/seed"
  git -C "$base/kipi-system" add .gitignore seed
  git -C "$base/kipi-system" commit --quiet -m seed
  git -C "$base/kipi-system" remote add origin "$base/origin.git"
  git -C "$base/kipi-system" push --quiet -u origin HEAD:main 2>/dev/null
  cp "$WORK/refusing-hook" "$base/kipi-system/.git/hooks/pre-commit"
  chmod +x "$base/kipi-system/.git/hooks/pre-commit"
  mkdir -p "$base/home"
  local worker_timeout=1800
  # The fake build writes its file at once and then sleeps 30. One second was not
  # enough for it to start on a busy machine, and the case went red for no fault.
  [ "$timeout" = "0" ] || worker_timeout=10

  PATH="$STUB:$PATH" HOME="$base/home" \
     KIPI_SKEL="$base/kipi-system" KIPI_STATE_DIR="$base/state" \
     KIPI_LINEAR_API_URL="http://127.0.0.1:$PORT/graphql" \
     KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" \
     KIPI_PR_REVIEWER="bash $WORK/fake-reviewer.sh" \
     KIPI_CODEX_RUNNER="bash $WORK/fake-codex.sh" KIPI_SECOND_RUNNER_FALLBACK="" \
     KIPI_NOTIFY="$WORK/notify.sh" \
     KIPI_OPENCODE_BIN="$STUB/opencode" KIPI_BEDROCK_PROBE=true \
     KIPI_TEST_CASE_DIR="$base" KIPI_TEST_STASH_FAIL="$stash_fail" \
     KIPI_TEST_SECOND_RUNNER="$second_runner" KIPI_TEST_TIMEOUT="$timeout" \
     KIPI_TEST_DONE_CLAIM="$done_claim" \
     KIPI_TEST_HOOK_COUNT="$base/hook-count" KIPI_WORKER_TIMEOUT="$worker_timeout" \
     bash "$WORKER" --apply --limit 1 > "$base/run.out" 2>&1
  rc=$?
  local wt="$base/state/worktrees/ask-811"
  local log="$base/state/linear-worker.log"

  if [ "$rc" = "0" ]; then ok "$name: worker completed its no-PR path"; else bad "$name: worker exit" "rc=$rc tail: $(tail -c 800 "$base/run.out")"; fi
  local calls expected_calls
  calls="$(wc -l < "$base/opencode.calls" 2>/dev/null | tr -d ' ')"
  expected_calls=2
  if [ "$second_runner" = "1" ] || [ "$timeout" = "1" ]; then expected_calls=1; fi
  if [ "$calls" = "$expected_calls" ]; then ok "$name: the expected build passes ran"; else bad "$name: build passes" "calls=$calls expected=$expected_calls"; fi
  if [ "$second_runner" = "1" ]; then
    local codex_calls
    codex_calls="$(wc -l < "$base/codex.calls" 2>/dev/null | tr -d ' ')"
    if [ "$codex_calls" = "1" ]; then
      ok "$name: the refused capability was handed to the second runner once"
    else
      bad "$name: second-runner handoff" "codex calls=$codex_calls"
    fi
  fi

  local dirty
  dirty="$(git -C "$wt" status --porcelain 2>/dev/null | grep -v -e '^?? \.linear-claims\.json$' -e '^?? \.sana-' -e '^?? \.codex-' || true)"
  if [ "$timeout" = "1" ]; then
    if [ -n "$dirty" ]; then
      ok "$name: the timed-out partial tree is left for the next attempt"
    else
      bad "$name: timed-out partial tree was stashed" "$dirty"
    fi
    if grep -aq "timeout, WIP commit refused, edits left in the tree" "$log" 2>/dev/null; then
      ok "$name: the run-duration row still says the edits are in the tree"
    else
      bad "$name: timeout outcome row" "$(tail -c 800 "$log")"
    fi
    if grep -aq "commit refused for good" "$log" 2>/dev/null; then
      bad "$name: the timed-out WIP tree was cleaned as a final refusal" "$(grep -a 'refused for good' "$log" | tail -2)"
    else
      ok "$name: the timed-out WIP tree was not cleaned"
    fi
    return 0
  fi
  if [ "$stash_fail" = "0" ]; then
    if [ -z "$dirty" ]; then
      ok "$name: the refused run left no uncommitted runner edits"
    else
      bad "$name: clean tree after the final verify refusal" "$dirty"
    fi
    if grep -aq "edits left in" "$log" 2>/dev/null; then
      bad "$name: no edits-left-in row" "$(grep -a 'edits left in' "$log" | tail -3)"
    else
      ok "$name: no edits-left-in row"
    fi
    local counts
    counts="$(stall_counts "$log")"
    if [ "$counts" = "0 0 1 none" ]; then
      ok "$name: stall-check counts the final refusal, and one is below the alert floor"
    else
      bad "$name: stall-check consumer count" "left/verify/refused/failure='$counts' expected='0 0 1 none'"
    fi
    # The stash list belongs to every worktree of the repo, so a refused build in
    # it is one "git stash pop" away from the main checkout (ASK-7872).
    local stashed ref kept
    stashed="$(git -C "$base/kipi-system" stash list)"
    if [ -z "$stashed" ]; then
      ok "$name: the shared stash list stays empty"
    else
      bad "$name: refused edits are in the shared stash list" "$stashed"
    fi
    ref="$(git -C "$base/kipi-system" for-each-ref --format='%(refname)' refs/kipi/refused/ASK-811/)"
    kept="$(git -C "$base/kipi-system" ls-tree -r --name-only "${ref:-none}" 2>/dev/null | grep -- '-output.txt')"
    if [ -n "$kept" ] && [ "$(git -C "$base/kipi-system" show "$ref:$kept" 2>/dev/null)" = "bad build" ]; then
      ok "$name: the refused edits can be read back from their ref"
    else
      bad "$name: refused edits are lost" "ref='$ref' kept='$kept'"
    fi
    if [ -n "$ref" ] && grep -aqF "$ref, tree is clean" "$log" 2>/dev/null; then
      ok "$name: the log names the ref"
    else
      bad "$name: no log row names the ref" "$(grep -a 'refused' "$log" | tail -2)"
    fi
    if [ "$done_claim" = "1" ]; then
      if [ ! -s "$MOVES" ] && ! grep -aq "verified already done" "$log"; then
        ok "$name: a refused build does not close its ticket"
      else
        bad "$name: a refused build closed its ticket" "$(tail -c 300 "$MOVES") $(grep -a 'already done' "$log" | tail -2)"
      fi
    fi
  else
    if grep -aq "could not keep the uncommitted edits" "$log" 2>/dev/null; then
      ok "$name: the final stash failure was exercised"
    else
      bad "$name: stash failure path" "$(tail -c 800 "$log")"
    fi
    if [ -n "$dirty" ]; then
      ok "$name: the failed stash left the refused edits in the tree"
    else
      bad "$name: expected dirty tree after failed stash" ""
    fi
    local row
    row="$(grep -a "edits left in" "$log" 2>/dev/null | tail -1)"
    case "$row" in
      *"WARN: ASK-811:"*"edits left in $wt"*) ok "$name: the failed stash logs an edits-left-in row for stall-check" ;;
      *) bad "$name: edits-left-in row" "row='$row'" ;;
    esac
    local counts
    counts="$(stall_counts "$log")"
    case "$counts" in
      "1 1 1 verify") ok "$name: stall-check counts the failed stash under verify" ;;
      *) bad "$name: stall-check consumer count" "refusals/verify/failure='$counts' expected='1 1 1 verify'" ;;
    esac
  fi

  local why
  if [ "$second_runner" = "1" ]; then
    if grep -aq "commit refused for good" "$log" 2>/dev/null; then
      ok "$name: the second runner's refused edits were kept on the ref"
    else
      bad "$name: second-runner closeout" "$(tail -c 800 "$log")"
    fi
    return 0
  fi
  why="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('ASK-811',{}).get('why',''))" "$base/state/linear-worker-attempts.json" 2>/dev/null)"
  case "$why" in
    *"commit refused by verify"*) ok "$name: the attempts ledger names verify" ;;
    *) bad "$name: attempts reason" "why='$why'" ;;
  esac
}

# Side by side: each case has its own repo, home and state, and one after the
# other they took 287s on a busy machine. A case that dies early prints no
# "ended" line, and that is a failure, not a smaller count.
PIDS=""; CASES=0
start_case() {
  CASES=$((CASES+1))
  ( run_case "$@"; echo "  ended $1" ) > "$WORK/case.$CASES.out" 2>&1 &
  PIDS="$PIDS $!"
}
start_case clean 0
start_case done-claim 0 0 0 1
start_case stash-fail 1
start_case second-runner 0 1
start_case timeout 0 0 1
# shellcheck disable=SC2086 # a list of pids; a bare wait would wait for the server
wait $PIDS
cat "$WORK"/case.*.out
PASS="$(cat "$WORK"/case.*.out | grep -c '^  ok ')"
FAIL="$(cat "$WORK"/case.*.out | grep -c '^  FAIL ')"
ENDED="$(cat "$WORK"/case.*.out | grep -c '^  ended ')"
[ "$ENDED" = "$CASES" ] || bad "every case ran to its end" "ended=$ENDED of $CASES"

echo "PASS $PASS  FAIL $FAIL"
[ "$FAIL" -eq 0 ]
